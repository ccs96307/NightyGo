import test from 'node:test';
import assert from 'node:assert/strict';
import {AnalysisPreviews, previewKey} from '../analysis-preview.js';

const position = {
  modelId:'B6', version:8, gpu:false, size:9, rules:'Japanese', handicap:0, toPlay:1,
  moves:[{color:1,loc:10},{color:2,loc:20}], komi:6.5, visits:128, maxSearchTimeMs:15000,
};

test('a preview requires the same engine input including turn, setup, passes and full move history', () => {
  const key = previewKey(position);
  assert.ok(key);
  assert.equal(key, previewKey(structuredClone(position)));
  for (const change of [
    {modelId:'B18'}, {version:12}, {gpu:true}, {size:13}, {rules:'Chinese'}, {handicap:2},
    {toPlay:2}, {komi:7.5}, {visits:512}, {maxSearchTimeMs:30000},
    {moves:[...position.moves, {color:1,loc:-1}, {color:2,loc:-1}]},
    {moves:[{op:4,loc:10},{op:5,loc:20},{op:6,loc:0}]},
    {moves:[{op:0,loc:1}, ...position.moves]},
  ]) assert.notEqual(key, previewKey({...position, ...change}));
  assert.equal(previewKey({...position, moves:Array(4097)}), null);
  assert.equal(previewKey({...position, komi:NaN}), null);
});

test('LRU retains searched data, not empty first roots, and is bounded and disposable', () => {
  const previews = new AnalysisPreviews();
  const snapshot = {rootVisits:23, candidates:[{loc:9,visits:14}]};
  for (let i = 0; i < 32; i++) previews.put('p' + i, snapshot);
  assert.deepEqual(previews.get('p0'), snapshot);
  previews.put('p32', snapshot);
  assert.equal(previews.get('p1'), undefined);
  previews.put('p0', {rootVisits:1,candidates:[]});
  assert.deepEqual(previews.get('p0'), snapshot);
  previews.put(null, snapshot);
  assert.equal(previews.get(null), undefined);
  previews.clear();
  assert.equal(previews.get('p0'), undefined);
});
