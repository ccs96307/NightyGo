import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../engine-worker.js', import.meta.url), 'utf8');

// A fake native tree only advances when the worker asks for more visits.
// A separate event queue makes cancellation deterministic on synchronous CPU backends.
function workerFixture() {
  const messages = [];
  const timers = [];
  let now = 0;
  const self = {postMessage: data => messages.push(data)};
  const context = vm.createContext({self, importScripts() {}, setTimeout: fn => timers.push(fn),
    performance: {now: () => ++now}});
  vm.runInContext(source, context);
  vm.runInContext(`
    preparePosition = () => {};
    const counts = new Map();
    searchStep = async (move, increment) => {
      const visits = (counts.get(move) || 0) + increment;
      counts.set(move, visits);
      return {visits, winrate:0.8, pv:visits ? [move, 3] : [], rootVisits:visits, rootWinrate:0.7};
    };
  `, context);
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
  type:'analyzeCandidates', requestId, moves:[], toPlay:1, komi:6.5,
  candidateLocs:[10,20], visits:1, continuous:true,
});

test('stop interrupts a CPU batch, and the next search continues real counts with inclusive PV', async () => {
  const worker = workerFixture();
  worker.post(request(1));
  await worker.tick();
  worker.post({type:'stopAnalysis', throughRequestId:1});
  worker.post({...request(2), continuous:false});
  for (let i = 0; i < 4; i++) await worker.tick();
  await worker.done();
  const candidates = id => worker.messages.filter(m => m.requestId === id && m.type === 'analysisCandidate');
  assert.deepEqual(candidates(1).map(m => m.candidate.loc), [10]);
  assert.deepEqual(candidates(2).map(m => m.candidate.loc), [10,20]);
  for (const {candidate, rootWinrate} of candidates(2)) {
    assert.equal(candidate.visits, 2);
    assert.equal(candidate.winrate, 0.8);
    assert.equal(candidate.pv[0], candidate.loc);
    assert.equal(rootWinrate, 0.7);
  }
});

test('a cancellation arriving before dispatch also stops the queued request', async () => {
  const worker = workerFixture();
  worker.post(request(5));
  worker.post({type:'stopAnalysis'}); // Already-open pages send the legacy form.
  await worker.done();
  assert.equal(worker.messages.at(-1).result.stopped, true);
  assert.equal(worker.messages.filter(m => m.type === 'analysisCandidate').length, 0);
});
