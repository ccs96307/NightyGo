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
async function load({bytes, size}, onProgress = () => {}) {
  boardSize = size;
  moduleInstance = await createKata({locateFile: name => new URL(`assets/engine/${name}`, self.location.href).href});
  onProgress('loadingNetwork');
  moduleInstance.FS.writeFile('/nightygo-model.bin.gz', new Uint8Array(bytes));
  const ok = await moduleInstance.ccall('kgeLoad','number',['string','number'],['/nightygo-model.bin.gz',boardSize],{async:true});
  if (!ok) throw new Error(moduleInstance.ccall('kgeError','string',[],[]));
  inferenceBatchLimit = moduleInstance._kgeInferenceBatchLimit();
  return {inferenceBatchLimit, version:moduleInstance.ccall('kgeModelVersion','number',[],[]),gpu:!!moduleInstance.ccall('kgeBackendIsGpu','number',[],[])};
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
    const maxLogit=Math.max(vals[0],vals[1],vals[2]);
    const probs=[vals[0],vals[1],vals[2]].map(x=>Math.exp(x-maxLogit));
    const probSum=probs.reduce((sum,x)=>sum+x,0);
    vals[0]=probs[0]/probSum;vals[1]=probs[1]/probSum;vals[2]=probs[2]/probSum;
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
const ANY_MOVE = -2;
const yieldToWorker = () => new Promise(resolve => setTimeout(resolve, 0));

// One WASM step keeps the native PUCT tree and returns its actual visit counts.
// Small, timed batches let a position change interrupt even a high-visit profile.
async function searchStep(move, visits) {
  const pvCap = 24;
  const counts = moduleInstance._malloc(8), rates = moduleInstance._malloc(8), leads = moduleInstance._malloc(8);
  const line = moduleInstance._malloc(4 * pvCap), length = moduleInstance._malloc(4);
  try {
    const args = [move, visits, 80, counts, rates, line, pvCap, length, leads];
    const ok = await moduleInstance.ccall('kgeSearchStep', 'number', args.map(() => 'number'), args, {async:true});
    if (!ok) throw Error(moduleInstance.ccall('kgeError', 'string', [], []));
    return {
      visits: moduleInstance.HEAP32[counts >> 2], rootVisits: moduleInstance.HEAP32[(counts >> 2) + 1],
      winrate: moduleInstance.HEAPF32[rates >> 2], rootWinrate: moduleInstance.HEAPF32[(rates >> 2) + 1],
      scoreLead: moduleInstance.HEAPF32[leads >> 2], rootScoreLead: moduleInstance.HEAPF32[(leads >> 2) + 1],
      pv: Array.from(moduleInstance.HEAP32.subarray(line >> 2, (line >> 2) + moduleInstance.HEAP32[length >> 2])),
    };
  } finally {
    [counts, rates, leads, line, length].forEach(ptr => moduleInstance._free(ptr));
  }
}

function rootMoveOrder() {
  const cap = boardSize * boardSize + 1;
  const out = moduleInstance._malloc(cap * 4);
  try {
    const n = moduleInstance._kgeRootOrder(out, cap);
    return Array.from(moduleInstance.HEAP32.subarray(out >> 2, (out >> 2) + n), loc => loc < 0 ? cap-1 : loc);
  } finally {
    moduleInstance._free(out);
  }
}

async function deepen(move, budget, milliseconds, shouldStop, onSample) {
  const start = performance.now();
  let snapshot = await searchStep(move, 0);
  const target = snapshot.visits + Math.max(1, budget);
  let batch = snapshot.visits ? Math.min(4, inferenceBatchLimit) : 1;
  let lastPublished = -Infinity;
  do {
    if (shouldStop()) break;
    const before = performance.now(), oldVisits = snapshot.visits;
    snapshot = await searchStep(move, Math.min(batch, target - oldVisits));
    await yieldToWorker();
    if (shouldStop()) break;
    const now = performance.now(), finished = snapshot.visits >= target || now - start >= milliseconds;
    if (finished || now - lastPublished >= 200) {
      onSample?.(snapshot);
      lastPublished = now;
    }
    if (finished || snapshot.visits <= oldVisits) break;
    // Target a short interruptible GPU/CPU batch, at most one native NN batch.
    batch = Math.max(1, Math.min(inferenceBatchLimit, Math.round(60 * (snapshot.visits - oldVisits) / Math.max(1, now - before))));
  } while (true);
  return snapshot;
}

async function searchMoves({moves, toPlay, komi, rules, handicap, visits, maxSearchTimeMs = 15000}, shouldStop = () => false) {
  const rulesFallback = preparePosition(moves, toPlay, komi, rules, handicap);
  const result = await deepen(ANY_MOVE, visits, maxSearchTimeMs, shouldStop);
  return {...result, rulesFallback, best: result.pv[0] ?? -1, stopped: shouldStop()};
}

async function analyzeCandidates({moves, toPlay, komi, rules, handicap, candidateLocs, visits = 128,
  maxSearchTimeMs = 15000, continuous = false, includeRootUpdates = false}, onUpdate, shouldStop) {
  const candidates = new Map();
  const total = candidateLocs.length;
  let round = 0, rulesFallback, rootSummary = {};
  let activeLocs = candidateLocs.slice();
  if (total && !shouldStop()) {
    rulesFallback = preparePosition(moves, toPlay, komi, rules, handicap);
    const timeSlice = maxSearchTimeMs / (total + 1);
    do {
      round++;
      // Let the policy-guided root pick its own moves. Equal-budget probes
      // below cannot bias its score, winrate or most-visited recommendation.
      const principal = await deepen(ANY_MOVE, visits, timeSlice, shouldStop);
      if (shouldStop()) break;
      const rootOrder = rootMoveOrder();
      if (continuous && includeRootUpdates) activeLocs = [...new Set([...rootOrder, ...candidateLocs])].slice(0, total);
      for (const loc of candidates.keys()) if (!activeLocs.includes(loc)) candidates.delete(loc);
      rootSummary = {rootVisits:principal.rootVisits, rootWinrate:principal.rootWinrate,
        rootScoreLead:principal.rootScoreLead, rootBestLoc:rootOrder[0] ?? null, rootOrder, candidateLocs:activeLocs};
      if (includeRootUpdates) onUpdate({type:'analysisRoot', round, ...rootSummary});
      for (const [index, loc] of activeLocs.entries()) {
        if (shouldStop()) break;
        const move = loc === boardSize * boardSize ? -1 : loc;
        onUpdate({type:'analysisProgress', current:index+1, total, loc, round});
        await deepen(move, visits, timeSlice, shouldStop, snapshot => {
          const {visits, winrate, scoreLead, pv} = snapshot;
          const candidate = {loc, visits, winrate, scoreLead, pv};
          candidates.set(loc, candidate);
          onUpdate({type:'analysisCandidate', candidate, ...rootSummary});
        });
      }
      if (!shouldStop()) onUpdate({type:'analysisRound', round});
    } while (continuous && !shouldStop());
  }
  const order = [...new Set([...(rootSummary.rootOrder || []), ...activeLocs])];
  return {rulesFallback, ...rootSummary, candidates:order.filter(loc => candidates.has(loc)).map(loc => candidates.get(loc)),
    rounds:round, stopped:shouldStop()};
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
      if(data.type==='load')result=await load(data,stage=>self.postMessage({requestId:data.requestId,type:'progress',stage}));
      else if(data.type==='analyze')result=await evaluateMoves(data);
      else if(data.type==='analyzeCandidates')result=await analyzeCandidates(data, message => self.postMessage({requestId:data.requestId, ...message}), () => data.requestId <= lastStoppedAnalysis);
      else if(data.type==='search')result=await searchMoves(data, () => data.requestId <= lastStoppedAnalysis);
      else throw new Error(`Unknown worker request: ${data.type}`);
      self.postMessage({requestId:data.requestId,type:data.type==='load'?'loaded':data.type,result});
    }catch(error){self.postMessage({requestId:data.requestId,type:'error',message:error.message||String(error)});}
  };
  requestQueue=requestQueue.then(run,run);
};
