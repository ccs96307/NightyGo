import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import {ReviewBatchError, ReviewCache, reviewScope} from '../review-cache.js';
import {parseSgf} from '../sgf-core.js';

// Exercise the page's action handlers without a browser or GPU. The live
// stream stop and the next worker reply are two independent async boundaries.
const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
const actions = app.slice(app.indexOf('async function withExclusiveAiAction('), app.indexOf('const AI_UI_I18N='));

function fixture(autoReply = false) {
  const [root] = parseSgf('(;SZ[9]KM[6.5];B[aa];W[bb])');
  const requests = [], moves = [];
  let stop, reply, dispatched;
  const started = new Promise(resolve => { dispatched = resolve; });
  const ctx = vm.createContext({
    root, current:root, board:[], path:[root], toPlay:1, preferredChild:node => node.children[0],
    analysisTask:new Promise(resolve => { stop = resolve; }),
    analysisActive:true, engineWorker:{}, engineReady:true, exclusiveAiAction:false,
    activeModelId:'A', modelVersion:8, modelBackendGpu:false, reviewWidth:4, reviewSession:null,
    ReviewBatchError, ReviewCache, reviewScope,
    gameKomi:() => Number(ctx.root.props.KM[0]), boardSize:() => 9,
    storedAiConfig:() => ({searchVisits:32, maxSearchTimeMs:5000}), movesForPath:() => [],
    stopAnalysis() { ctx.analysisActive = false; },
    toggleAnalysis() { ctx.analysisActive = true; },
    engineRequest(type, payload) {
      requests.push(type);
      dispatched();
      return new Promise(resolve => {
        reply = () => resolve(type === 'search' ? {best:10, visits:32, winrate:0.5}
          : payload.frames.map(() => ({whiteWinrate:0.6})));
        if (autoReply) reply();
      });
    },
    appendMove:(...move) => moves.push(move), reportAiFailure:error => { throw error; },
    $:() => ({}), addEventListener() {}, toast() {}, tr() {}, setAiProgress() {},
    hideAiProgress() {}, renderReviewResults() {}, refreshAnalysisButton() {},
  });
  vm.runInContext(actions, ctx);
  return {ctx, stop, started, reply:() => reply(), requests, moves};
}

test('queued actions cannot follow a new SGF, a navigation or a replacement engine', async () => {
  for (const action of ['playAiMove', 'reviewGame']) {
    for (const change of [
      ctx => { [ctx.root] = parseSgf('(;SZ[9]KM[6.5])'); ctx.current = ctx.root; ctx.board = []; },
      ctx => { ctx.current = ctx.root.children[0]; ctx.board = []; },
      ctx => { ctx.engineWorker = {}; },
      ctx => { ctx.root.props.KM = ['7.5']; },
    ]) {
      const {ctx, stop, requests, moves} = fixture(true);
      const result = ctx[action]();
      change(ctx);
      stop();
      await result;
      assert.deepEqual(requests, []);
      assert.deepEqual(moves, []);
      assert.equal(ctx.reviewSession, null);
      assert.equal(ctx.exclusiveAiAction, false);
    }
  }
});

test('removing the continuation while its parent is selected cancels a queued review', async () => {
  const {ctx, stop, requests} = fixture(true);
  const result = ctx.reviewGame();
  ctx.root.children.length = 0;
  stop();
  await result;
  assert.deepEqual(requests, []);
  assert.equal(ctx.reviewSession, null);
});

test('only the original position and engine can commit an AI move after search', async () => {
  for (const change of [null, ctx => { ctx.board = []; }, ctx => { ctx.engineWorker = {}; }]) {
    const {ctx, stop, started, reply, moves} = fixture();
    const result = ctx.playAiMove();
    stop();
    await started;
    change?.(ctx);
    reply();
    await result;
    assert.deepEqual(moves, change ? [] : [[1,1]]);
  }
});

test('an active review allows browsing but rejects a late batch from a retired engine', async () => {
  for (const replace of [false, true]) {
    const {ctx, stop, started, reply} = fixture();
    const result = ctx.reviewGame();
    stop();
    await started;
    ctx.current = ctx.root.children[0];
    ctx.board = [];
    if (replace) ctx.engineWorker = {};
    reply();
    await result;
    assert.equal(ctx.reviewSession.state, replace ? 'interrupted' : 'complete');
    assert.equal(ctx.reviewSession.points.length, replace ? 0 : 3);
    assert.equal(vm.runInContext('reviewCache.rates.size', ctx), replace ? 0 : 3);
    assert.equal(ctx.analysisActive, !replace);
  }
});
