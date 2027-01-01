import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {parseSgf} from '../../web/sgf-core.js';
import {decodePoint, isSgfPass, replayPath} from '../../web/sgf-position.js';
import {moveRules, playMove} from '../../web/move-legality.js';
import {compareFrames, regressionPositions} from './tree-sgf.mjs';

const positions = await regressionPositions();
test('original regression positions cover three sizes and six rule presets', () => {
  assert.deepEqual(new Set(positions.map(p => p.size)), new Set([9,13,19]));
  assert.deepEqual(new Set(positions.map(p => p.rules)),
    new Set(['Japanese', 'Chinese', 'New Zealand', 'AGA', 'Chinese-OGS', 'Tromp-Taylor']));
  assert.equal(new Set(positions.map(p => p.sgfSha256)).size, positions.length);
});
for (const p of positions) test('legal main line: '+p.name, async () => {
  const path = new URL('fixtures/tree/'+p.name, import.meta.url);
  const games = parseSgf(await readFile(path,'utf8'));
  assert.equal(games.length, 1);
  const nodes = [games[0]], rules = moveRules(p.rules);
  // A plain SGF replay accepts repetitions in puzzle records. Here, also
  // enforce the actual ko rule and alternate turns at every move.
  while (nodes.at(-1).children.length) {
    const node = nodes.at(-1);
    assert.equal(node.children.length, 1);
    const next = node.children[0];
    const state = replayPath(nodes);
    const [point] = next.props[state.toPlay === 1 ? 'B' : 'W'];
    if (!isSgfPass(point, p.size))
      playMove(state.board, state.toPlay, ...decodePoint(point,p.size), rules, state.koHistory);
    nodes.push(next);
  }
  const state = replayPath(nodes);
  assert.equal(state.toPlay, p.toPlay);
  if (p.name.includes('ko')) {
    assert.equal(state.captures[1], 1);
    assert.throws(() => playMove(state.board,2,2,2,rules,state.koHistory), /repetition/);
  }
  if (p.name.includes('life')) {
    const alive = playMove(state.board,2,1,0,rules,state.koHistory).grid;
    for (const x of [0,2]) assert.throws(() => playMove(alive,1,x,0,rules), /Illegal move/);
  }
  if (p.name.includes('handicap')) assert.equal(p.handicap, 2);
  if (p.name.includes('middle')) assert.ok(nodes.length > 60);
  if (p.name.includes('tromp')) assert.ok(state.last.pass);
});

test('each serial/batch comparison catches transient PV and ownership changes', () => {
  const frame = JSON.stringify({pv:['C3','D4'],ownership:[0.5,-0.4]});
  const serial = [frame,frame];
  assert.ok(compareFrames(serial,serial,2,'exact'));
  for (const altered of [frame.replace('D4','D5'),frame.replace('0.5','0.500001')])
    assert.throws(() => compareFrames(serial,[altered,frame],2,'diverged'), /visit 1/);
  assert.throws(() => compareFrames(serial,[frame],2,'short'), /frame count/);
});
