/* KataGo WASM runs off the UI thread. Model bytes are sent by the page and never uploaded. */
importScripts('assets/engine/kataeval.js');
let moduleInstance, boardSize = 19, inferenceBatchLimit = 16;
let lastStoppedAnalysis = 0;
let latestRequestId = 0;
function preparePosition(moves, toPlay, komi, rules = '', handicap = 0) {
  const bytes = Math.max(1, moves.length) * 4;
  const locations = moduleInstance._malloc(bytes), operations = moduleInstance._malloc(bytes);
  try {
    moves.forEach((event, i) => {
      moduleInstance.HEAP32[(locations >> 2) + i] = event.loc;
      moduleInstance.HEAP32[(operations >> 2) + i] = event.op ?? event.color;
    });
    const ok = moduleInstance.ccall('kgeSetPosition', 'number', [...Array(5).fill('number'), 'string', 'number'],
      [locations, operations, moves.length, toPlay, komi, rules, handicap]);
    if (!ok) throw Error(moduleInstance.ccall('kgeError', 'string', [], []));
    return ok === 2 ? rules : '';
  } finally {
    moduleInstance._free(locations);
    moduleInstance._free(operations);
  }
}
// These are ceilings, not a VRAM estimate. The compiled engine also caps
// the row count by shape, scratch memory and per-dispatch limits.
function transformerRows(adapter, hardware) {
  const info = adapter?.info;
  if (!info?.vendor || info.isFallbackAdapter || adapter.isFallbackAdapter ||
      /swiftshader|llvmpipe|software/i.test([info.vendor,info.architecture,info.description].join(' '))) return 1;
  const cores = hardware.hardwareConcurrency || 1;
  const memory = hardware.deviceMemory; // approximate host RAM, not GPU memory
  if (cores < 4 || (memory && memory < 4) ||
      !(adapter.limits?.maxStorageBufferBindingSize >= 128 * 1024 * 1024)) return 1;
  if (cores >= 8 && memory >= 8 && /^(nvidia|amd)$/i.test(info.vendor)) return cores >= 12 ? 8 : 4;
  return 2;
}
async function configureInference(engine) {
  if (!engine._kgeSetTransformerRows || !self.navigator?.gpu) return 1;
  try {
    const adapter = await self.navigator.gpu.requestAdapter({powerPreference:'high-performance'});
    const rows = transformerRows(adapter, self.navigator);
    engine._kgeSetTransformerRows(rows);
    return rows;
  } catch {
    // A failed optional hint must not prevent Dawn or WASM fallback loading.
    engine._kgeSetTransformerRows(1);
    return 1;
  }
}
let warmedPosition = null, networkStarted = false;
// Raw territory requests only. Do not memoize benchmark probes or substitute
// policy logits for searched win rates. The worker owns a single model.
const territoryCache = new Map();
async function territoryFor(position) {
  const key = positionKey(position);
  const cached = territoryCache.get(key);
  if (cached) {
    territoryCache.delete(key);
    territoryCache.set(key,cached);
    return cached;
  }
  const raw = warmedPosition?.key === key ? warmedPosition.result : await evaluateMoves(position);
  const map = {ownership:raw.ownership, rulesFallback:raw.rulesFallback};
  if (key.length <= 65536) {
    if (territoryCache.size >= 32) territoryCache.delete(territoryCache.keys().next().value);
    territoryCache.set(key,map);
  }
  return map;
}
async function prepareModule() {
  if (!moduleInstance) {
    moduleInstance = await createKata({locateFile: name => new URL(`assets/engine/${name}`, self.location.href).href});
  }
}
// Prefer the browser's native inflater on large binary networks. The
// trailing ISIZE is untrusted: cap the allocation, require the exact
// length, and let gzip validate the checksum before handing off to WASM.
// Keep the original zlib path for small/unsupported/legacy files.
async function networkFile(buffer) {
  const compressed = new Uint8Array(buffer);
  const original = () => ({bytes:compressed, path:'/nightygo-model.bin.gz'});
  if (compressed.length < 8 * 1024 * 1024 || compressed[0] !== 31 || compressed[1] !== 139 ||
      typeof DecompressionStream !== 'function' || typeof ReadableStream !== 'function') return original();
  const size = new DataView(buffer).getUint32(buffer.byteLength - 4, true);
  if (!size || size > 384 * 1024 * 1024 || size > compressed.length * 2) return original();
  let reader;
  try {
    // Do not copy the input into a Blob or concatenate chunks a second time.
    const output = new Uint8Array(size);
    let input = 0, offset = 0;
    reader = new ReadableStream({
      pull(controller) {
        if (input >= compressed.length) return controller.close();
        controller.enqueue(compressed.subarray(input, input + 262144));
        input += 262144;
      }
    }).pipeThrough(new DecompressionStream('gzip')).getReader();
    while (true) {
      const {done,value} = await reader.read();
      if (done) break;
      if (offset + value.length > size) {
        await reader.cancel();
        return original();
      }
      output.set(value,offset);
      offset += value.length;
    }
    if (offset === size) return {bytes:output,path:'/nightygo-model.bin'};
  } catch { /* A missing codec or rejected stream uses the original loader. */ }
  finally { reader?.releaseLock(); }
  return original();
}
async function load(data, onProgress = () => {}) {
  boardSize = data.size;
  territoryCache.clear();
  warmedPosition = null;
  // The app creates one worker per network. Direct worker clients can also
  // load again: never give them the previous engine's retained search tree.
  if (networkStarted) moduleInstance = null;
  await prepareModule();
  networkStarted = true;
  const adapterRows = await configureInference(moduleInstance);
  onProgress('loadingNetwork');
  const {bytes,path} = await networkFile(data.bytes);
  // The page transfers this ArrayBuffer. MEMFS may take ownership rather than
  // duplicating it. The single-worker evaluator borrows the parsed model, not
  // the file, so release compressed bytes on both success and failure.
  moduleInstance.FS.writeFile(path, bytes, {canOwn:true});
  data.bytes = null;
  try {
    const ok = await moduleInstance.ccall('kgeLoad','number',['string','number'],[path,boardSize],{async:true});
    if (!ok) throw new Error(moduleInstance.ccall('kgeError','string',[],[]));
  } finally {
    moduleInstance.FS.unlink(path);
  }
  inferenceBatchLimit = moduleInstance._kgeInferenceBatchLimit();
  const gpu = !!moduleInstance.ccall('kgeBackendIsGpu','number',[],[]);
  // Unlike reviewBatch, tree predictions share a single serial MCTS history.
  // Never opt in on fallback adapters, on CPU or above either row limit.
  if (gpu && adapterRows >= 2 && inferenceBatchLimit >= 2) moduleInstance._kgeSetTreePrefetch?.(-1);
  return {inferenceBatchLimit, reviewWidth:gpu && adapterRows >= 8 && inferenceBatchLimit >= 8 ? 8 : 4,
    version:moduleInstance.ccall('kgeModelVersion','number',[],[]),gpu};
}

function positionKey({moves, toPlay, komi, rules = '', handicap = 0}) {
  return JSON.stringify([boardSize, moves, toPlay, komi, rules, handicap]);
}

async function warmNetwork(position, requestId) {
  // Let queued foreground requests take priority. Prime GPU shaders with one
  // raw eval only: never touch MCTS visits, RNG, or searched candidates.
  await yieldToWorker();
  if (latestRequestId !== requestId) return;
  const result = await evaluateMoves(position);
  warmedPosition = {key: positionKey(position), result};
}

function normalizeValue(vals) {
  const maxLogit=Math.max(vals[0],vals[1],vals[2]);
  const probs=[vals[0],vals[1],vals[2]].map(x=>Math.exp(x-maxLogit));
  const probSum=probs.reduce((sum,x)=>sum+x,0);
  vals[0]=probs[0]/probSum;vals[1]=probs[1]/probSum;vals[2]=probs[2]/probSum;
}
async function reviewBatch({frames, komi, rules = '', handicap = 0}) {
  if (!Array.isArray(frames) || !frames.length || frames.length > 8) throw Error('Invalid review batch');
  const words = frames.reduce((n, frame) => n + 2 + frame.moves.length * 2, 0);
  const input = moduleInstance._malloc(words * 4);
  const output = moduleInstance._malloc(frames.length * 5 * 4);
  try {
    const heap = moduleInstance.HEAP32;
    let index = input >> 2;
    for (const {moves, toPlay} of frames) {
      heap[index++] = toPlay;
      heap[index++] = moves.length;
      for (const event of moves) {
        heap[index++] = event.op ?? event.color;
        heap[index++] = event.loc;
      }
    }
    const ok = await moduleInstance.ccall('kgeEvalReview', 'number',
      ['number','number','number','number','string','number','number'],
      [input, words, frames.length, komi, rules, handicap, output], {async:true});
    if (!ok) throw Error(moduleInstance.ccall('kgeError','string',[],[]));
    return frames.map((_, i) => {
      const start = (output >> 2) + i * 5;
      const vals = Array.from(moduleInstance.HEAPF32.subarray(start, start+3));
      normalizeValue(vals);
      return {whiteWinrate:vals[0] + 0.5 * vals[2], rulesFallback:ok === 2 ? rules : ''};
    });
  } finally {
    moduleInstance._free(output);
    moduleInstance._free(input);
  }
}
async function evaluateMoves({moves,toPlay,komi,rules,handicap}) {
  const rulesFallback = preparePosition(moves, toPlay, komi, rules, handicap);
  const hw = boardSize * boardSize;
  const policy = moduleInstance._malloc((hw + 1) * 4), value = moduleInstance._malloc(5 * 4), owner = moduleInstance._malloc(hw * 4);
  try {
    const ok = await moduleInstance.ccall('kgeEvalSeq','number',Array(9).fill('number'),[0,0,-1,toPlay,komi,0,policy,value,owner],{async:true});
    if (!ok) throw new Error(moduleInstance.ccall('kgeError','string',[],[]));
    const vals = Array.from(moduleInstance.HEAPF32.subarray(value >> 2,(value >> 2)+5));
    // KataGo returns win/loss/no-result logits; normalize before exposing percentages.
    normalizeValue(vals);
    const logits = Array.from(moduleInstance.HEAPF32.subarray(policy >> 2,(policy >> 2)+hw+1));
    const ownership = Array.from(moduleInstance.HEAPF32.subarray(owner >> 2,(owner >> 2)+hw));
    const best = logits.map((v,loc)=>({loc,score:v})).filter(x=>Number.isFinite(x.score)).sort((a,b)=>b.score-a.score);
    // Match KataGo's reported winrate, with half credit for a draw/no-result.
    // Keep the normalized three-way distribution available to existing callers.
    const whiteWinrate = vals[0] + 0.5 * vals[2];
    const out = {value:vals, whiteWinrate, winrate:toPlay === 2 ? whiteWinrate : 1-whiteWinrate,
      candidates:best, ownership, rulesFallback};
    return out;
  } finally {
    for (const ptr of [policy, value, owner]) moduleInstance._free(ptr);
  }
}
// A scheduler.yield() continuation can outrank incoming cancellation
// messages indefinitely on CPU-only searches. Use ordinary posted tasks,
// not priority continuations or a chain of clamped timers. The worker
// serializes requests; at most one playout loop is awaiting a task.
const tickChannel = typeof MessageChannel === 'function' ? new MessageChannel() : null;
function yieldToWorker() {
  return new Promise(resolve => {
    if (!tickChannel) return setTimeout(resolve, 0);
    tickChannel.port1.onmessage = () => {
      tickChannel.port1.onmessage = null;
      resolve();
    };
    tickChannel.port2.postMessage(null);
  });
}
const GTP_COLUMNS = 'ABCDEFGHJKLMNOPQRSTUVWXYZ';

function boardLocation(vertex) {
  if (vertex === 'pass') return -1;
  const column = GTP_COLUMNS.indexOf(vertex[0]);
  const row = boardSize - Number(vertex.slice(1));
  if (column < 0 || column >= boardSize || !Number.isInteger(row) || row < 0 || row >= boardSize) {
    throw Error('Invalid KataGo analysis coordinate: ' + vertex);
  }
  return row * boardSize + column;
}

async function advanceTree(visits) {
  const count = await moduleInstance.ccall('kgeKataStep', 'number', ['number'], [visits], {async:true});
  if (count < 0) throw Error(moduleInstance.ccall('kgeError', 'string', [], []));
  return count;
}

function treeSnapshot(toPlay) {
  const json = moduleInstance.ccall('kgeKataSnapshot', 'string', [], []);
  if (!json) throw Error(moduleInstance.ccall('kgeError', 'string', [], []));
  const {rootInfo, moveInfos, ownership} = JSON.parse(json);
  // KaTrain reads KataGo's "order". Weight, edge visits and play selection
  // can differ, so sorting by visits or win rate would change the ranking.
  const candidates = moveInfos.sort((a, b) => a.order - b.order).slice(0, 8).map(move => {
    const loc = boardLocation(move.move);
    return {loc:loc === -1 ? boardSize * boardSize : loc, visits:move.visits,
      winrate:move.winrate, scoreLead:move.scoreLead, pv:move.pv.map(boardLocation)};
  });
  return {rootVisits:rootInfo.visits, rootWinrate:rootInfo.winrate, rootScoreLead:rootInfo.scoreLead,
    rootBestLoc:candidates[0]?.loc ?? null, candidates,
    ownership:toPlay === 1 ? ownership.map(value => -value) : ownership};
}

// Sample only live work. The root can already contain thousands of
// visits on entry, and verifier evaluations are not new MCTS visits.
function performanceWindow(initialVisits, clock = () => performance.now()) {
  const sample = visits => {
    const stats = moduleInstance?._kgeTreePrefetchStats
      ? JSON.parse(moduleInstance.ccall('kgeTreePrefetchStats','string',[],[])) : {};
    return {at:clock(), visits, ...stats,
      calls:stats.singles + stats.pairs + stats.quads + stats.octets};
  };
  const samples = [sample(initialVisits)];
  return visits => {
    const now = sample(visits);
    samples.push(now);
    while (samples.length > 2 && (samples[1].at <= now.at - 1000 || samples.length > 32)) samples.shift();
    const prior = samples[0];
    const ms = now.at - prior.at;
    const calls = now.calls - prior.calls;
    const lookups = now.lookups - prior.lookups;
    return {
      vps:ms > 0 ? 1000 * (visits - prior.visits) / ms : null,
      inferenceMs:calls > 0 ? (now.inferenceMs - prior.inferenceMs) / calls : null,
      hitRate:lookups > 0 ? (now.hits - prior.hits) / lookups : null,
      rows:now.rows ?? null,
    };
  };
}

async function analyzeCandidates({moves, toPlay, komi, rules, handicap, visits = 128,
  maxSearchTimeMs = 15000, continuous = false, includeRootUpdates = false}, onUpdate, shouldStop) {
  if (!Number.isSafeInteger(visits) || visits < 1 || !(maxSearchTimeMs > 0)) throw Error('Invalid search budget');
  let latest = {candidates:[], rootVisits:0, rootBestLoc:null}, rounds = 0;
  if (shouldStop()) return {...latest, rounds, stopped:true};
  const rulesFallback = preparePosition(moves, toPlay, komi, rules, handicap);
  let count = await advanceTree(0), batch = 1, lastPublished = -Infinity;
  let nextMemoryCheck = 0;
  const measure = continuous ? performanceWindow(count) : null;
  // When KataGo promoted a searched child, the subtree already belongs to
  // this exact board. Publish it before waiting for another GPU dispatch.
  if (continuous && count > 1 && !shouldStop()) {
    latest = treeSnapshot(toPlay);
    if (latest.candidates.length) {
      onUpdate?.({type:'analysisRoot',round:1,...latest});
      lastPublished = performance.now();
    }
  }
  // The budget is for the entire root. A resumed round adds visits to the
  // retained tree, whose children all come from the same instant in time.
  do {
    const target = count + visits, deadline = performance.now() + maxSearchTimeMs;
    rounds++;
    while (count < target && !shouldStop()) {
      // mallinfo walks the heap. Sample infrequently; never reset visits
      // or report a truncated search as a completed budget.
      if (count >= nextMemoryCheck && moduleInstance._kgeKataMemoryLow) {
        nextMemoryCheck = count + 1024;
        if (moduleInstance._kgeKataMemoryLow()) {
          if (!continuous) throw Error('KataGo search memory limit');
          if (count > 0) {
            latest = treeSnapshot(toPlay);
            onUpdate?.({type:'analysisRoot',round:rounds,...latest});
          }
          return {...latest,rounds,rulesFallback,memoryPaused:true};
        }
      }
      const before = performance.now(), prior = count;
      count = await advanceTree(Math.min(batch, target - count));
      await yieldToWorker();
      const now = performance.now();
      const finished = count >= target || now >= deadline || count <= prior;
      // Report the first *searched* child immediately. One root visit
      // normally has only the NN evaluation and no visited moves. Waiting
      // for the normal refresh timer here can hide several real playouts.
      const waitingForChild = !latest.candidates.length && count <= 8;
      const refreshMs = count <= 16 ? 100 : 250;
      if (!shouldStop() && (finished || waitingForChild || now - lastPublished >= refreshMs)) {
        latest = treeSnapshot(toPlay);
        if (measure) latest.performance = measure(count);
        if (continuous && includeRootUpdates) {
          // Tabs opened before the service worker update expect per-move messages.
          // Every one is drawn from this same snapshot.
          const order = latest.candidates.map(move => move.loc);
          onUpdate?.({type:'analysisRoot', round:rounds, ...latest, rootOrder:order, candidateLocs:order});
          for (const candidate of latest.candidates) onUpdate?.({type:'analysisCandidate', candidate});
        } else {
          onUpdate?.({type:'analysisRoot', round:rounds, ...latest});
        }
        lastPublished = now;
      }
      if (count <= prior) return {...latest, rounds, rulesFallback, stopped:shouldStop()};
      // A cache hit is not an estimate of the next neural leaf's cost.
      // Ramp up instead of jumping from one visit to sixteen in one step.
      const targetBatch = Math.round(60 * (count - prior) / Math.max(1, now - before));
      batch = waitingForChild && !latest.candidates.length ? 1 :
        Math.max(1, Math.min(16, batch * 2, targetBatch));
      if (finished) break;
    }
  } while (continuous && !shouldStop());
  return {...latest, rounds, rulesFallback, stopped:shouldStop()};
}

async function searchMoves(options, shouldStop) {
  const result = await analyzeCandidates({...options, continuous:false}, null, shouldStop);
  const first = result.candidates[0];
  if (!first && !result.stopped) throw Error('KataGo did not return a move');
  const best = first && first.loc !== boardSize * boardSize ? first.loc : -1;
  return {...result, best, visits:result.rootVisits, winrate:result.rootWinrate};
}
let requestQueue=Promise.resolve();
self.onmessage=({data})=>{
  if (data.type === 'stopAnalysis') {
    // An already-open page may still use the previous stop message format.
    const cutoff = Number.isSafeInteger(data.throughRequestId) ? data.throughRequestId : latestRequestId;
    lastStoppedAnalysis = Math.max(lastStoppedAnalysis, cutoff);
    return;
  }
  latestRequestId = Math.max(latestRequestId, data.requestId);
  const run=async()=>{
    try{
      let result;
      if(data.type==='prepare')await prepareModule();
      else if(data.type==='load')result=await load(data,stage=>self.postMessage({requestId:data.requestId,type:'progress',stage}));
      else if(data.type==='reviewBatch')result=await reviewBatch(data);
      else if(data.type==='analyze'){
        result = data.territoryOnly ? await territoryFor(data) : warmedPosition && warmedPosition.key === positionKey(data)
          ? warmedPosition.result : await evaluateMoves(data);
        warmedPosition = null;
      }
      else if(data.type==='analyzeCandidates')result=await analyzeCandidates(data, message => self.postMessage({requestId:data.requestId, ...message}), () => data.requestId <= lastStoppedAnalysis);
      else if(data.type==='search')result=await searchMoves(data, () => data.requestId <= lastStoppedAnalysis);
      else throw new Error(`Unknown worker request: ${data.type}`);
      if (data.type === 'analyzeCandidates' && data.diagnostics && moduleInstance._kgeTreePrefetchStats) {
        result.treePrefetch = JSON.parse(moduleInstance.ccall('kgeTreePrefetchStats','string',[],[]));
      }
      self.postMessage({requestId:data.requestId,type:data.type==='load'?'loaded':data.type,result});
      if (data.type === 'load' && data.warmup && result.gpu) {
        // Loading already succeeded. A later real request must report its own
        // error, never a second response for the completed load.
        try { await warmNetwork(data.warmup, data.requestId); }
        catch (error) { console.warn('KataGo warm-up skipped:', error); }
      }
    }catch(error){self.postMessage({requestId:data.requestId,type:'error',message:error.message||String(error)});}
  };
  requestQueue=requestQueue.then(run,run);
};
