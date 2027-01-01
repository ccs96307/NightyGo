import test from 'node:test';
import assert from 'node:assert/strict';
import {parseSgf} from '../sgf-core.js';
import {ReviewCache, reviewScope} from '../review-cache.js';

function line(sgf) {
  const nodes = parseSgf(sgf);
  while (nodes.at(-1).children.length) nodes.push(nodes.at(-1).children[0]);
  return nodes;
}

const storage = () => ({
  raw: null,
  getItem() { return this.raw; },
  setItem(_, value) { this.raw = value; },
});
const scope = nodes => reviewScope(nodes[0], 'model-a', 13, false, {searchVisits:32});
const evaluate = frames => frames.map(({moves}) => ({whiteWinrate:moves.length / 100}));

async function review(cache, nodes, callback = evaluate, key = scope(nodes), isCurrent) {
  const frames = [];
  for await (const frame of cache.samples(nodes, key, callback, isCurrent)) frames.push(frame);
  return frames;
}

test('four-position batches keep snapshots and resume after cancellation, including a zero rate', async () => {
  const store = storage(), nodes = line('(;SZ[9];B[aa];W[bb];B[];W[cc];B[dd];W[ee];B[ff];W[gg])');
  const batches = [];
  let current = true;
  const partial = await review(new ReviewCache(store), nodes, (frames, move) => {
    batches.push(frames.map(f => f.moves.length));
    if (move === 4) current = false;
    return evaluate(frames);
  }, scope(nodes), () => current);
  assert.deepEqual(batches, [[0,1,2,3],[4,5,6,7]]);
  assert.equal(partial.length, 4);
  assert.ok(!store.raw.includes('model-a'));
  batches.length = 0;
  const resumed = await review(new ReviewCache(store), nodes, frames => {
    batches.push(frames.map(f => f.moves.length));
    return evaluate(frames);
  });
  assert.deepEqual(batches, [[4,5,6,7],[8]]);
  assert.deepEqual(resumed.map(f => f.wr), nodes.map((_, i) => i / 100));
  assert.equal(resumed.filter(f => f.cached).length, 4);
  const hot = await review(new ReviewCache(store), nodes, () => assert.fail('unexpected search'));
  assert.deepEqual(hot.map(f => f.wr), resumed.map(f => f.wr));
});

test('reuse the common branch only, preserve hidden setup baselines, ignore comments', async () => {
  const cache = new ReviewCache(null);
  const sgf = '(;SZ[9]HA[2]AB[aa][bb];PL[B];B[];AE[aa]PL[W];W[dd];B[gg])';
  const cold = await review(cache, line(sgf));
  assert.equal(cold[3].visible, false);
  const annotated = await review(cache, line(sgf.replace(';B[]',';C[text];B[]TR[ff]')));
  assert.ok(annotated.every(f => f.cached));
  assert.equal(annotated.at(-1).index, 6);
  for (const [before, after, prefix] of [
    ['B[gg]', 'B[ff]', 5], ['W[dd]', 'W[ee]', 4], ['AE[aa]', 'AE[bb]', 3],
    ['PL[W]', 'PL[B]', 3], ['B[]', 'B[cc]', 2],
  ]) {
    const next = await review(cache, line(sgf.replace(before,after)));
    assert.deepEqual(next.map(f => f.cached), next.map((_, i) => i < prefix));
  }
});

test('model, backend, budget, size, rules, komi and handicap invalidate prior checkpoints', async () => {
  const cache = new ReviewCache(null), sgf = '(;SZ[9]KM[6.5]RU[Japanese];B[aa])', nodes = line(sgf);
  await review(cache, nodes);
  for (const [id, version, gpu, searchVisits] of [
    ['model-b',13,false,32], ['model-a',14,false,32], ['model-a',13,true,32], ['model-a',13,false,128],
  ]) {
    const other = reviewScope(nodes[0], id, version, gpu, {searchVisits});
    assert.ok((await review(cache, nodes, evaluate, other)).every(f => !f.cached));
  }
  for (const [before, after] of [['9','13'], ['Japanese','Chinese'], ['6.5','7.5'], ['SZ[9]','SZ[9]HA[2]']]) {
    assert.ok((await review(cache, line(sgf.replace(before, after)))).every(f => !f.cached));
  }
});

test('failed or partial results never poison the cache; bounded despite blocked or corrupt storage', async () => {
  const nodes = line('(;SZ[9];B[aa];W[bb])'), store = storage();
  store.raw = 'not JSON';
  const cache = new ReviewCache(store, 2);
  for (const bad of [[], [{whiteWinrate:0.3}], [1,0,NaN].map(whiteWinrate => ({whiteWinrate}))]) {
    await assert.rejects(review(cache, nodes, () => bad), /Incomplete/);
  }
  assert.ok((await review(cache, nodes)).every(f => !f.cached));
  assert.equal(JSON.parse(store.raw).length, 2);
  const retry = await review(new ReviewCache(store), nodes);
  assert.deepEqual(retry.map(f => f.cached), [false,true,true]);
  const blocked = new ReviewCache({
    getItem() { throw Error('blocked'); },
    setItem() { throw Error('quota'); },
  });
  await review(blocked, nodes);
  assert.ok((await review(blocked, nodes)).every(f => f.cached));
});

test('negotiated B8 review uses one full dispatch plus tail with identical ordered rates', async () => {
  const nodes = line('(;SZ[9];B[aa];W[bb];B[];W[cc];B[dd];W[ee];B[ff];W[gg];B[hh])');
  const batches = [], results = [];
  const cache = new ReviewCache(storage());
  for await (const frame of cache.samples(nodes,scope(nodes), frames => {
    batches.push(frames.length);
    return evaluate(frames);
  },undefined,8)) results.push(frame);
  assert.deepEqual(batches,[8,2]);
  assert.deepEqual(results, await review(new ReviewCache(storage()),nodes));
});
