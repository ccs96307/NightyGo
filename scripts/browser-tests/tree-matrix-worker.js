// Regression-only worker. Recreate the entire module on each size/mode
// transition, then test real position changes without reloading the model.
importScripts('assets/engine/kataeval.js');

async function run({file, expectedHash, positions, mode, visits}) {
  let adapter;
  for (let i = 0; i < 4 && !adapter; ++i) {
    adapter = await navigator.gpu?.requestAdapter({powerPreference:'high-performance'});
    if (!adapter) await new Promise(resolve => setTimeout(resolve, 250));
  }
  if (!adapter || adapter.info.isFallbackAdapter || adapter.isFallbackAdapter)
    throw Error('Hardware WebGPU required');
  const {vendor, architecture, device, description} = adapter.info;
  if (!vendor || /swiftshader|llvmpipe|software/i.test([vendor, architecture, description].join(' ')))
    throw Error('Software adapter cannot establish hardware parity');
  const m = await createKata({locateFile:name => new URL('assets/engine/'+name,self.location.href).href});
  const error = () => Error(m.ccall('kgeError','string',[],[]));
  const stats = () => JSON.parse(m.ccall('kgeTreePrefetchStats','string',[],[]));
  const path = '/local.bin.gz', size = positions[0].size;
  m._kgeSetTransformerRows(8);
  const bytes = await file.arrayBuffer();
  const hash = await crypto.subtle.digest('SHA-256', bytes);
  if (Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2,'0')).join('') !== expectedHash)
    throw Error('Expected official B11 weights');
  m.FS.writeFile(path,new Uint8Array(bytes),{canOwn:true});
  try {
    if (!await m.ccall('kgeLoad','number',['string','number'],[path,size],{async:true})) throw error();
  } finally {
    m.FS.unlink(path);
  }
  const limit = m._kgeInferenceBatchLimit();
  if (!m._kgeBackendIsGpu() || limit < 8) throw Error('Eight hardware rows required, got '+limit);
  // Hold the eight-row allocation fixed to simulate a convolutional net whose
  // model limit exceeds the adapter's safe width. Restore the explicit B8
  // hint before running the matrix, including the unbounded adaptive mode.
  for (const hint of [1, 2, 4, 8]) {
    m._kgeSetTransformerRows(hint);
    for (const requested of [-1, 8]) {
      if (m._kgeSetTreePrefetch(requested) !== Number(hint > 1) || stats().maxRows !== hint)
        throw Error('Incorrect prefetch limit for adapter hint '+hint+' and mode '+requested);
    }
  }
  if (m._kgeSetTreePrefetch(mode) !== Number(mode !== 0)) throw Error('Cannot set prefetch mode '+mode);

  function prepare({moves,toPlay,rules,komi,handicap}) {
    const bytes = Math.max(1,moves.length)*4;
    const locations = m._malloc(bytes), ops = m._malloc(bytes);
    try {
      m.HEAP32.set(moves.map(x => x.loc), locations>>2);
      m.HEAP32.set(moves.map(x => x.op ?? x.color), ops>>2);
      const ok = m.ccall('kgeSetPosition','number',[...Array(5).fill('number'),'string','number'],
        [locations,ops,moves.length,toPlay,komi,rules,handicap]);
      if (!ok) throw error();
      if (ok !== 1) throw Error('Unexpected rules fallback: '+rules);
      if (stats().pending) throw Error('Unconsumed rows survived a position change');
    } finally {
      m._free(locations);
      m._free(ops);
    }
  }
  async function step(count) {
    const result = await m.ccall('kgeKataStep','number',['number'],[count],{async:true});
    if (result < 0) throw error();
    return result;
  }
  const cases = [];
  for (const position of positions) {
    if (position.size !== size) throw Error('Mixed board sizes');
    prepare(position);
    if (await step(0) !== 0) throw Error('Unexpected visits at new position '+position.name);
    const frames = [], start = performance.now();
    for (let i=1; i<=visits; ++i) {
      const count = await step(1);
      const frame = m.ccall('kgeKataSnapshot','string',[],[]);
      if (!frame) throw error();
      const {rootInfo, ownership} = JSON.parse(frame);
      if (count !== i || rootInfo.visits !== i || !Number.isFinite(rootInfo.winrate) ||
          !Number.isFinite(rootInfo.scoreLead) || ownership.length !== size*size ||
          !ownership.every(Number.isFinite)) throw Error(position.name+' invalid snapshot '+i);
      frames.push(frame);
    }
    cases.push({name:position.name, frames, elapsedMs:performance.now()-start, stats:stats()});
  }
  return {gpu:{vendor,architecture,device,description}, limit, cases};
}

self.onmessage = async ({data}) => {
  try { self.postMessage({result:await run(data)}); }
  catch (error) { self.postMessage({error:error.stack || String(error)}); }
};
