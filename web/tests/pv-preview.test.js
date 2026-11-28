import test from 'node:test';
import assert from 'node:assert/strict';
import {variationFrames} from '../pv-preview.js';

test('replaying a PV including pass, capture and illegal suffix leaves the game intact', () => {
  const original = [[0,0],[0,0]];
  const first = [[1,0],[0,0]];
  const last = [[0,2],[0,0]];
  const play = (grid, color, x, y) => {
    if (x === 0 && y === 0 && color === 1) return {grid: first, captured:[]};
    if (grid === first && x === 1 && y === 0 && color === 2) return {grid: last, captured:[[0,0]]};
    throw Error('occupied');
  };
  const frames = variationFrames(original, 1, [0,1,-1,1], play);
  assert.equal(frames.length, 4);
  assert.deepEqual([...frames[1].labels], [[0,1]]);
  assert.deepEqual([...frames[2].labels], [[1,2]]);
  assert.equal(frames[3].grid, last);
  assert.equal(frames[3].loc, -1);
  assert.deepEqual(original, [[0,0],[0,0]]);
});

test('ko validation starts with the real preceding position', () => {
  const prior = [[2,0],[0,0]];
  const frames = variationFrames([[0,1],[0,0]], 2, [0], (_grid,_color,_x,_y,enforce,previous) => {
    assert.equal(enforce,true);
    assert.equal(previous,prior);
    throw Error('ko');
  },prior);
  assert.equal(frames.length,1);
});
