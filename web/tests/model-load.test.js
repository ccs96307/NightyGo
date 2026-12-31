import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {createModelHandoff} from '../model-storage.js';

test('the transient import slot is one-shot, bounded, model-specific and expires', async () => {
  const slot = createModelHandoff(undefined, 5);
  const bytes = new ArrayBuffer(128);
  slot.remember('a', bytes);
  assert.equal(slot.take('a'), bytes);
  assert.equal(slot.take('a'), null);
  slot.remember('a', bytes);
  assert.equal(slot.take('b'), null);
  assert.equal(slot.take('a'), null);
  slot.remember('large', {byteLength:17 * 1024 ** 2});
  assert.equal(slot.take('large'), null);
  slot.remember('b', bytes);
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(slot.take('b'), null);
});

const source = readFileSync(new URL('../engine-worker.js', import.meta.url), 'utf8');
const position = {moves:[{loc:10, color:1}], toPlay:2, komi:6.5, rules:'Japanese', handicap:0};
const network = () => ({type:'load', size:9, bytes:new ArrayBuffer(128), warmup:position});

function fixture({gpu = true, fail = false} = {}) {
  const events = [], messages = [];
  let written;
  const self = {postMessage(message) {
    messages.push(message);
    events.push(message.type);
  }};
  const context = vm.createContext({
    self, importScripts() {}, setTimeout, events,
    async createKata() {
      events.push('create');
      return {
        FS:{
          writeFile(path, view, options) { written = {path, buffer:view.buffer, canOwn:options.canOwn}; },
          unlink(path) { assert.equal(path, written.path); events.push('unlink'); },
        },
        _kgeInferenceBatchLimit: () => 1,
        ccall(name) {
          switch (name) {
            case 'kgeLoad': return !fail;
            case 'kgeError': return 'failed';
            case 'kgeModelVersion': return 13;
            case 'kgeBackendIsGpu': return gpu;
            default: throw Error(name);
          }
        },
      };
    },
  });
  vm.runInContext(source, context);
  vm.runInContext('evaluateMoves = async () => { events.push("eval"); return {whiteWinrate:.3}; }', context);
  let requestId = 0;
  return {
    events, messages,
    written: () => written,
    async post(data) {
      self.onmessage({data:{...data, requestId:++requestId}});
      await vm.runInContext('requestQueue', context);
    },
  };
}

test('compile once, transfer without copying, notify before GPU warmup and reuse one exact raw eval', async () => {
  const worker = fixture(), load = network();
  await worker.post({type:'prepare'});
  await worker.post(load);
  assert.equal(worker.written().buffer, load.bytes);
  assert.equal(worker.written().canOwn, true);
  assert.deepEqual(worker.events, ['create','prepare','progress','unlink','loaded','eval']);
  await worker.post({...position, type:'analyze'});
  assert.equal(worker.messages.at(-1).result.whiteWinrate, .3);
  assert.equal(worker.events.filter(e => e === 'eval').length, 1);
  await worker.post({...position, type:'analyze'});
  assert.equal(worker.events.filter(e => e === 'eval').length, 2);
});

test('warmup cannot be reused across different positions or rules', async () => {
  for (const change of [{moves:[]}, {toPlay:1}, {komi:7.5}, {rules:'Chinese'}, {handicap:2}]) {
    const worker = fixture();
    await worker.post(network());
    await worker.post({...position, ...change, type:'analyze'});
    assert.equal(worker.events.filter(e => e === 'eval').length, 2);
  }
});

test('preloading never evaluates on CPU or ahead of a queued foreground request', async () => {
  const cpu = fixture({gpu:false});
  await cpu.post(network());
  assert.deepEqual(cpu.events, ['create','progress','unlink','loaded']);
  const gpu = fixture();
  await Promise.all([gpu.post(network()), gpu.post({...position, komi:5.5, type:'analyze'})]);
  assert.deepEqual(gpu.events, ['create','progress','unlink','loaded','eval','analyze']);
});

test('direct clients replacing the model get a fresh module without the previous search or warm result', async () => {
  const worker = fixture();
  await worker.post(network());
  await worker.post({...network(), warmup:null});
  await worker.post({...position, type:'analyze'});
  assert.equal(worker.events.filter(e => e === 'create').length, 2);
  assert.equal(worker.events.filter(e => e === 'eval').length, 2);
});

test('a rejected network releases its temporary file and never warms up', async () => {
  const worker = fixture({fail:true});
  await worker.post(network());
  assert.deepEqual(worker.events, ['create','progress','unlink','error']);
  assert.equal(worker.messages.at(-1).message, 'failed');
});
