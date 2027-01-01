import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../engine-worker.js', import.meta.url), 'utf8');

function workerFixture({emptyFirst = false, retained = 0} = {}) {
  const messages = [], timers = [];
  let now = 0, visits = retained;
  const self = {postMessage: data => messages.push(data)};
  const context = vm.createContext({self, importScripts() {}, setTimeout: fn => timers.push(fn),
    performance: {now: () => ++now}});
  vm.runInContext(source, context);
  context.engine = {
    ccall(name, _type, _types, args) {
      if (name === 'kgeKataStep') return (visits += args[0]);
      if (name !== 'kgeKataSnapshot') throw Error(name);
      // Intentionally neither visits nor win rate order. PV includes the first move and a pass.
      return JSON.stringify({ownership:[-.3,.8],rootInfo:{visits,winrate:.7,scoreLead:6.5}, moveInfos:emptyFirst && visits === 1 ? [] : [
        {order:1,move:'T1',visits:Math.floor(visits/3),winrate:.82,scoreLead:3.5,pv:['T1','pass']},
        {order:0,move:'Q4',visits:Math.floor(visits/4),winrate:.73,scoreLead:5.5,pv:['Q4','Q16']},
      ]});
    },
  };
  vm.runInContext('preparePosition = () => {}; moduleInstance = engine;', context);
  return {
    messages,
    post: data => self.onmessage({data}),
    async tick() {
      await new Promise(resolve => setImmediate(resolve));
      timers.shift()?.();
      await new Promise(resolve => setImmediate(resolve));
    },
    done: () => vm.runInContext('requestQueue', context),
  };
}

const request = requestId => ({
  type:'analyzeCandidates', requestId, moves:[], toPlay:2, komi:6.5, visits:16,
});

test('one budget yields one ranked snapshot with side-to-move win rates, leads and PVs', async () => {
  const worker = workerFixture();
  worker.post(request(1));
  for (let i=0; i<8; i++) await worker.tick();
  await worker.done();
  const result = worker.messages.at(-1).result;
  assert.equal(result.rootVisits,16);
  assert.equal(result.rootBestLoc,300);
  assert.equal(result.rootWinrate,.7);
  assert.equal(result.rootScoreLead,6.5);
  assert.deepEqual(Array.from(result.ownership),[-.3,.8]);
  const actual = JSON.parse(JSON.stringify(result.candidates));
  assert.deepEqual(actual, [
    {loc:300,visits:4,winrate:.73,scoreLead:5.5,pv:[300,72]},
    {loc:360,visits:5,winrate:.82,scoreLead:3.5,pv:[360,-1]},
  ]);
  const updates = worker.messages.filter(m => m.type === 'analysisRoot');
  assert.deepEqual(JSON.parse(JSON.stringify(updates.at(-1).candidates)),actual);
});

test('continuous analysis stops between batches and resumes from retained root visits', async () => {
  const worker = workerFixture();
  worker.post({...request(1),continuous:true});
  for (let i=0; i<4; i++) await worker.tick();
  worker.post({type:'stopAnalysis', throughRequestId:1});
  worker.post({...request(2),type:'search',toPlay:1});
  for (let i=0; i<8; i++) await worker.tick();
  await worker.done();
  const stopped = worker.messages.find(m => m.type === 'analyzeCandidates');
  assert.equal(stopped.result.stopped,true);
  const next = worker.messages.at(-1).result;
  assert.ok(next.visits >= stopped.result.rootVisits + 16);
  assert.equal(next.best,300);
  assert.deepEqual(Array.from(next.ownership),[.3,-.8]);
  assert.equal(next.winrate,.7);
});

test('a cancellation arriving before dispatch also stops the queued request', async () => {
  const worker = workerFixture();
  worker.post(request(5));
  worker.post({type:'stopAnalysis'});
  await worker.done();
  assert.equal(worker.messages.at(-1).result.stopped, true);
  assert.equal(worker.messages.length,1);
});

test('a real child is published at visit two without waiting for a refresh tick', async () => {
  const worker = workerFixture({emptyFirst:true});
  worker.post(request(1));
  await worker.tick();
  await worker.tick();
  const early = worker.messages.filter(m => m.type === 'analysisRoot');
  assert.deepEqual(early.map(m => m.rootVisits), [1,2]);
  assert.equal(early[0].candidates.length, 0);
  assert.equal(early[1].candidates.length, 2);
  for (let i = 0; i < 8; i++) await worker.tick();
  await worker.done();
  assert.equal(worker.messages.at(-1).result.rootVisits, 16);
});

test('software and low-resource adapters keep conservative transformer ceilings', () => {
  const context = vm.createContext({self:{}, importScripts() {}});
  vm.runInContext(source, context);
  const rows = vm.runInContext('transformerRows', context);
  const adapter = {info:{vendor:'nvidia'}, limits:{maxStorageBufferBindingSize:134217728}};
  const fast = {hardwareConcurrency:16,deviceMemory:8};
  assert.equal(rows(null, fast), 1);
  assert.equal(rows({...adapter,info:{vendor:'google',architecture:'swiftshader'}}, fast), 1);
  assert.equal(rows({...adapter,isFallbackAdapter:true}, fast), 1);
  assert.equal(rows({...adapter,limits:{}}, fast), 1);
  assert.equal(rows(adapter, {...fast, deviceMemory:2}), 1);
  assert.equal(rows(adapter, {...fast, hardwareConcurrency:4}), 2);
  assert.equal(rows(adapter, {...fast,hardwareConcurrency:8}), 4);
  assert.equal(rows(adapter, fast), 8);
  assert.equal(rows({...adapter,info:{vendor:'apple'}}, fast), 2);
});

test('paired tree inference requires both the device hint and the loaded FP32 engine', async () => {
  const adapter = {info:{vendor:'nvidia'}, limits:{maxStorageBufferBindingSize:134217728}};
  async function load(device, engineLimit, gpu = true) {
    const calls = [];
    const self = {navigator:{gpu:{requestAdapter:async () => device}, hardwareConcurrency:8,deviceMemory:8}};
    const context = vm.createContext({self,importScripts() {},engine:{
      FS:{writeFile() {},unlink() {}},
      _kgeSetTransformerRows:n => calls.push('hint:'+n),
      _kgeInferenceBatchLimit:() => engineLimit,
      _kgeSetTreePrefetch:n => calls.push('pair:'+n),
      ccall:name => name === 'kgeBackendIsGpu' ? Number(gpu) : 1,
    }});
    vm.runInContext(source, context);
    await vm.runInContext('moduleInstance = engine; load({size:19,bytes:new ArrayBuffer(1)})', context);
    return calls;
  }
  assert.deepEqual(await load(adapter,4), ['hint:4','pair:-1']);
  assert.deepEqual(await load(adapter,1), ['hint:4']);
  assert.deepEqual(await load(adapter,16,false), ['hint:4']);
  assert.deepEqual(await load(null,16), ['hint:1']);
  assert.deepEqual(await load({...adapter,isFallbackAdapter:true},4), ['hint:1']);
});

test('large binary network inflates to exact bytes and rejects a corrupt gzip trailer', async () => {
  const {gzipSync} = await import('node:zlib');
  const context = vm.createContext({self:{}, importScripts() {}, DecompressionStream, ReadableStream});
  vm.runInContext(source, context);
  const unpack = vm.runInContext('networkFile', context);
  const raw = Buffer.alloc(8*1024*1024, 19);
  // Stored gzip blocks also exercise the chunk boundary without random data.
  const file = Uint8Array.from(gzipSync(raw,{level:0}));
  const binary = await unpack(file.buffer);
  assert.equal(binary.path, '/nightygo-model.bin');
  assert.equal(Buffer.compare(raw,binary.bytes),0);
  file[file.length-8] ^= 1;
  const original = await unpack(file.buffer);
  assert.equal(original.path, '/nightygo-model.bin.gz');
  assert.equal(original.bytes.buffer,file.buffer);
  file.fill(255,-4);
  assert.equal((await unpack(file.buffer)).path,original.path);
  assert.equal((await unpack(new ArrayBuffer(0))).path,original.path);
});

test('live telemetry excludes retained visits and uses measured dispatch and lookup deltas', () => {
  let ms = 0;
  const stats = {singles:15,pairs:6,quads:1,octets:0,lookups:10,hits:5,inferenceMs:190,rows:4};
  const context = vm.createContext({self:{}, importScripts() {}, engine:{
    _kgeTreePrefetchStats:1, ccall:() => JSON.stringify(stats),
  }});
  vm.runInContext(source,context);
  const sample = vm.runInContext('moduleInstance = engine; performanceWindow',context)(1000,() => ms);
  assert.equal(sample(1000).vps,null);
  Object.assign(stats, {hits:6,lookups:14,pairs:8,singles:16,inferenceMs:250});
  ms=500;
  assert.deepEqual({...sample(1020)}, {vps:40,hitRate:0.25,inferenceMs:20,rows:4});
  ms=1500;
  assert.deepEqual({...sample(1030)}, {vps:10,hitRate:null,inferenceMs:null,rows:4});
});

test('territory-only LRU keys full history and rules, evicts and never substitutes a search', async () => {
  let calls = 0;
  const context = vm.createContext({self:{}, importScripts() {}, raw:() => ({
    ownership:[++calls], candidates:[{}], rulesFallback:'',
  })});
  vm.runInContext(source,context);
  const territory = vm.runInContext('evaluateMoves=raw; territoryFor',context);
  const p = {moves:[{op:1,loc:4}],toPlay:2,komi:6.5,rules:'Chinese'};
  assert.equal((await territory(p)).candidates,undefined);
  await territory({...p,rules:'Japanese'});
  await territory({...p,moves:[{op:1,loc:3}]});
  assert.equal((await territory(p)).ownership[0],1);
  assert.equal(calls,3);
  for(let i=0;i<32;i++) await territory({...p,komi:i});
  assert.equal((await territory(p)).ownership[0],36);
});

test('memory pressure preserves real visits, pauses live work and rejects a fixed search', async () => {
  const context = vm.createContext({self:{}, importScripts() {}, performance:{now:()=>0}, engine:{
    _kgeKataMemoryLow:() => 1,
  }});
  vm.runInContext(source,context);
  const analyze = vm.runInContext(`preparePosition=()=>''; moduleInstance=engine;
    advanceTree=async()=>7312; treeSnapshot=()=>({rootVisits:7312,candidates:[]}); analyzeCandidates`,context);
  const updates = [];
  const result = await analyze({...request(1),continuous:true}, row=>updates.push(row), ()=>false);
  assert.equal(result.memoryPaused,true);
  assert.equal(updates[0].rootVisits,7312);
  await assert.rejects(analyze(request(2), null, ()=>false), /search memory limit/);
});

test('promoted subtree publishes real candidates before one more playout completes', async () => {
  const worker = workerFixture({retained:64});
  worker.post({...request(1),continuous:true});
  await new Promise(resolve => setImmediate(resolve));
  const first = worker.messages[0];
  assert.equal(first.rootVisits,64);
  assert.equal(first.candidates.length,2);
  worker.post({type:'stopAnalysis',throughRequestId:1});
  await worker.tick();
  await worker.done();
});
