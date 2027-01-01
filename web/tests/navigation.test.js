import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import {parseSgf, serializeSgf, variationMoveCounts} from '../sgf-core.js';
import {isSgfPass, replayPath, sgfBoardSize} from '../sgf-position.js';
import {moveRules, playMove} from '../move-legality.js';

const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
const actions = app.slice(app.indexOf('const lastContinuation ='), app.indexOf('function updateComment('));
function fixture(sgf) {
  const [root] = parseSgf(sgf);
  const ctx = vm.createContext({
    root, path:[root], toPlay:1, BLACK:1, WHITE:2, dirty:false, prefs:{sound:'off'},
    boardSize:() => sgfBoardSize(root), replayPath, moveRules, playMove, isSgfPass,
    reviewSession:null, refresh() {}, saveRecovery() {}, tr:key => key,
    toast(message) { throw Error(message); },
  });
  vm.runInContext(actions, ctx);
  ctx.rebuild();
  return ctx;
}

test('undo and forward stay on the visited variation without reordering or duplicating SGF nodes', () => {
  const ctx = fixture('(;SZ[9](;B[aa];W[bb])(;B[cc]C[first])(;B[cc]C[second];W[dd];B[ee]))');
  const before = serializeSgf(ctx.root);
  const selected = ctx.root.children[2];
  ctx.navigateTo(selected.children[0]);
  ctx.pendingLinePoint = 'ee';
  ctx.previous();
  assert.equal(ctx.pendingLinePoint, null);
  ctx.previous();
  assert.deepEqual(variationMoveCounts(ctx.path, ctx.preferredChild), {played:0, total:3});
  ctx.next();
  assert.equal(ctx.current, selected);
  ctx.previous();
  ctx.appendMove(2,2);
  assert.equal(ctx.current, selected);
  assert.equal(ctx.dirty, false);
  assert.equal(serializeSgf(ctx.root), before);
  ctx.previous();
  ctx.root.children.pop();
  ctx.next();
  assert.equal(ctx.current, ctx.root.children[0], 'removed variations cannot be resurrected');
});

test('a new branch becomes the active continuation; replays and legacy passes reuse it', () => {
  const ctx = fixture('(;SZ[9];B[tt]C[pass])');
  ctx.appendMove(0,0,true);
  assert.equal(ctx.current.props.C[0], 'pass');
  assert.equal(ctx.dirty, false);
  ctx.previous();
  ctx.appendMove(2,2);
  const branch = ctx.current;
  assert.equal(ctx.dirty, true);
  ctx.previous();
  ctx.next();
  assert.equal(ctx.current, branch);
  ctx.previous();
  ctx.appendMove(2,2);
  assert.equal(ctx.current, branch);
  assert.equal(ctx.root.children.length, 2);
});

test('a matching vertex is not enough when actor, setup or next-player metadata changes', () => {
  const ctx = fixture('(;SZ[9](;W[cc])(;AB[aa]B[cc])(;PL[B]B[cc]))');
  ctx.appendMove(2,2);
  assert.equal(ctx.root.children.length, 4);
  assert.equal(ctx.board[0][0], 0);
});
