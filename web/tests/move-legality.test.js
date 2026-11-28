import test from 'node:test';
import assert from 'node:assert/strict';
import {parseSgf} from '../sgf-core.js';
import {historyEntry, moveRules, playMove} from '../move-legality.js';
import {replayPath} from '../sgf-position.js';

test('SGF accounts for self-captures as opponent prisoners under the named rules', () => {
  for (const rule of ['NZ','New Zealand','Tromp-Taylor','Japanese','Chinese','AGA','']) {
    const [root] = parseSgf('(;SZ[3]RU['+rule+']AB[ba]AW[ca][ab][bb]PL[B];B[aa])');
    const nodes = [root,root.children[0]];
    if (['NZ','New Zealand','Tromp-Taylor'].includes(rule)) {
      const {board,captures} = replayPath(nodes);
      assert.deepEqual(board, [[0,0,2],[2,2,0],[0,0,0]]);
      assert.deepEqual(captures,{1:0,2:2});
    } else assert.throws(() => replayPath(nodes), /Illegal move/);
  }
  assert.throws(() => playMove([[0,2,0],[2,0,0],[0,0,0]],1,0,0,moveRules('nz')));
});

test('a triple-ko cycle can repeat under simple ko but not positional or situational superko', () => {
  const start = Array.from({length:19},()=>Array(19).fill(0));
  const shape=['..W..','.W.W.','.BWB.','..B..','.....'];
  for (let i=0;i<3;i++) for (let y=0;y<5;y++) for (let x=0;x<5;x++) {
    const color='.BW'.indexOf(shape[y][x]);
    if (color) start[y][i*6+x]=i===1?3-color:color;
  }
  for (const name of ['Japanese','Chinese','Chinese-OGS','AGA','New Zealand','Tromp-Taylor','']) {
    const rules=moveRules(name), history=[historyEntry(start,1)];
    let board=start, player=1;
    const moves=[[2,1],[8,1],[14,1],[2,2],[8,2],[14,2]];
    for (const [i,[x,y]] of moves.entries()) {
      if (i===5 && !['Japanese','Chinese'].includes(name)) {
        assert.throws(()=>playMove(board,player,x,y,rules,history), /repetition/);
        break;
      }
      board=playMove(board,player,x,y,rules,history).grid;
      player=3-player;
      history.push(historyEntry(board,player));
      if (!i) assert.throws(()=>playMove(board,player,2,2,rules,history),/repetition/);
      if (i===5) assert.deepEqual(board,start);
    }
  }
});

test('situational superko distinguishes the next player and resets on SGF setup edits', () => {
  const [root]=parseSgf('(;SZ[3]RU[AGA]PL[W];W[aa];B[];AE[aa]PL[B])');
  const middle=root.children[0], pass=middle.children[0], setup=pass.children[0];
  const {koHistory,board}=replayPath([root,middle,pass,setup]);
  assert.deepEqual(koHistory,[historyEntry(board,1)]);
  const after=playMove(board,1,1,1,moveRules('AGA')).grid;
  const prior=[historyEntry(after,1), ...koHistory];
  assert.doesNotThrow(()=>playMove(board,1,1,1,moveRules('AGA'),prior));
  assert.throws(()=>playMove(board,1,1,1,moveRules('Tromp-Taylor'),prior),/repetition/);
});

test('explicit PL changes clear the immediate ko under simple ko while superko still checks old states', () => {
  const before='AB[bc][dc][cd]AW[ca][bb][db][cc]PL[B]';
  for (const rule of ['Japanese','AGA','Chinese-OGS']) {
    const [root] = parseSgf('(;SZ[5]RU['+rule+']'+before+';B[cb];PL[B];PL[W])');
    const line=[root];while(line.at(-1).children.length)line.push(line.at(-1).children[0]);
    const {board,toPlay,koHistory}=replayPath(line), rules=moveRules(rule);
    const retake = ()=>playMove(board,toPlay,2,2,rules,koHistory);
    if (rule==='Japanese') assert.doesNotThrow(retake);
    else assert.throws(retake,/repetition/);
  }
});
