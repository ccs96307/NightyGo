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
    rootMoveOrder = () => [20,10];
    const counts = new Map();
    searchStep = async (move, increment) => {
      const visits = (counts.get(move) || 0) + increment;
      counts.set(move, visits);
      return {visits, scoreLead:2.5, winrate:0.8, pv:visits ? [move, 3] : [], rootVisits:counts.get(-2) || 0, rootScoreLead:6.5, rootWinrate:0.7};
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
  await worker.tick();
  worker.post({type:'stopAnalysis', throughRequestId:1});
  worker.post({...request(2), continuous:false});
  for (let i = 0; i < 6; i++) await worker.tick();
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

test('free search can recommend a move outside the policy shortlist and supplies point leads', async () => {
  const worker = workerFixture();
  worker.post({...request(7), candidateLocs:[10], includeRootUpdates:true});
  for (let i=0; i<3; i++) await worker.tick();
  worker.post({type:'stopAnalysis', throughRequestId:7});
  await worker.tick();
  await worker.done();
  const root = worker.messages.find(row => row.type === 'analysisRoot');
  assert.equal(root.rootBestLoc, 20);
  assert.equal(root.rootScoreLead, 6.5);
  const final = worker.messages.at(-1).result;
  assert.deepEqual(Array.from(final.candidates, row => row.loc), [20]);
  assert.equal(final.candidates[0].scoreLead, 2.5);
});
