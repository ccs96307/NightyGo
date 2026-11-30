import test from 'node:test';
import assert from 'node:assert/strict';
import {checkThresholds,compare} from '../../scripts/browser-tests/candidate-report.mjs';

import {canonicalRules} from '../../scripts/browser-tests/parity-fixture.mjs';

const moves = ['A1','B1','C1','D1','E1','F1','G1','H1'];
function snapshot(coordinates) {
  return {modelSha256:'same-model',sgfSha256:'same-game',rules:'Chinese-OGS',komi:6.5,currentPlayer:'W',
    rootInfo:{visits:1024,winrate:.25,scoreLead:-3},
    moveInfos:coordinates.map((move,order)=>({order,move,visits:30,winrate:.25,scoreLead:-3}))};
}
test('compares the complete union including missing and additional candidates', () => {
  const native=snapshot(moves),web=snapshot(['B1','A1',...moves.slice(2,7),'J1']);
  web.moveInfos.reverse(); // Native JSON can be returned in a different array order.
  Object.assign(web.moveInfos.at(-1),{winrate:.30,scoreLead:-2});
  const r=compare(native,web);
  assert.equal(r.top1,false);assert.equal(r.overlap,7);assert.equal(r.union,9);
  const first=r.rows.find(c=>c.move==='B1');
  assert.equal(first.rankDelta,-1);assert.ok(Math.abs(first.winDeltaPp-5)<1e-10);assert.equal(first.leadDelta,1);
  assert.equal(r.rows.find(c=>c.move==='H1').web,null);
  assert.equal(r.rows.find(c=>c.move==='J1').native,null);
});
test('rejects incomplete and incomparable comparisons', () => {
  const native=snapshot(moves);
  for (const patch of [{currentPlayer:'B'},{modelSha256:'other'},{sgfSha256:'other'},
    {rules:'Japanese'},{komi:7.5},{rootInfo:{...native.rootInfo,visits:120}}]) {
    assert.throws(()=>compare(native,{...native,...patch}));
  }
  assert.throws(()=>compare(native,snapshot(moves.slice(0,7))));
  assert.throws(()=>compare(native,snapshot([...moves.slice(0,7),moves[0]])));
});

test('gates every candidate and rejects absence or swaps for exact rank', () => {
  const n=snapshot(moves), swapped=snapshot(['B1','A1',...moves.slice(2)]), missing=snapshot([...moves.slice(0,7),'K1']);
  for(const s of [swapped,missing]) assert.throws(()=>checkThresholds(compare(n,s),{exactRank:true}));
  const changed=snapshot(moves);
  changed.moveInfos[7].winrate+=.06;
  changed.moveInfos[7].scoreLead-=1.5;
  const r=compare(n,changed);
  assert.throws(()=>checkThresholds(r,{maxWinrateDeltaPp:5}));
  assert.throws(()=>checkThresholds(r,{maxLeadDelta:1}));
  assert.doesNotThrow(()=>checkThresholds(r,{exactRank:true,maxWinrateDeltaPp:7,maxLeadDelta:2}));
});

test('normalizes the full KaTrain JSON rule descriptor without conflating different settings', () => {
  const descriptor={tax:'NONE',ko:'POSITIONAL',whiteHandicapBonus:'N',scoring:'AREA',friendlyPassOk:true,hasButton:false,suicide:false};
  assert.equal(canonicalRules(descriptor),canonicalRules('Chinese-OGS'));
  assert.equal(canonicalRules(JSON.stringify(descriptor)),canonicalRules(descriptor));
  assert.notEqual(canonicalRules({...descriptor,suicide:true}),canonicalRules(descriptor));
});
