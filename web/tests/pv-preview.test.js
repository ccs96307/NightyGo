import test from 'node:test';
import assert from 'node:assert/strict';
import {variationFrames} from '../pv-preview.js';
import {historyEntry, moveRules, playMove} from '../move-legality.js';

test('PV retains captures and passes, stops at an occupied point and leaves the board intact', () => {
  const grid = [[0,0,0],[2,0,0],[0,0,0]];
  const history = [historyEntry(grid,1)];
  const frames = variationFrames(grid,1,[0,1,-1,1],moveRules('Japanese'),history);
  assert.equal(frames.length,4);
  assert.deepEqual([...frames[1].labels],[[0,1]]);
  assert.deepEqual([...frames[2].labels],[[1,2]]);
  assert.deepEqual(frames[3].grid,frames[2].grid);
  assert.equal(frames[3].loc,-1);
  assert.equal(history.length,1);
  assert.equal(grid[0][0],0);
});

test('a PV honors ko in the actual game and the legality of multi-stone self-capture', () => {
  const grid = [[0,1,2],[2,2,0],[0,0,0]], rules = moveRules('New Zealand');
  const captured = playMove(grid,1,0,0,rules).grid;
  const history = [historyEntry(captured,2),historyEntry(grid,1)];
  assert.equal(variationFrames(grid,1,[0],rules,history).length,1);
  const line = variationFrames(grid,1,[0],rules,[historyEntry(grid,1)]);
  assert.equal(line.length,2);
  assert.equal(line[1].labels.size,0);
  assert.deepEqual(line[1].grid,captured);
  assert.equal(variationFrames(grid,1,[0],moveRules('Japanese'),history).length,1);
});
