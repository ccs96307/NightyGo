import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import test from 'node:test';
import {compareWebGPU,generateReport} from '../../scripts/browser-tests/webgpu-ab.mjs';

const dir=new URL('../../scripts/browser-tests/',import.meta.url);
const snapshot=JSON.parse(readFileSync(new URL('fixtures/webgpu-b11-1024.json',dir),'utf8'));
// Reuse a real search result, but use synthetic timing for deterministic assertions.
function sample(ms=1000) {
  const s=structuredClone(snapshot);
  s.roundSeconds=ms/1000;
  s.timing={workerLoadMs:32,rawMs:4,totalMs:ms,vps:s.requestedRootVisits*1000/ms,
    firstCandidate:{count:1,visits:2,ms:10},firstEight:{count:8,visits:330,ms:200}};
  return s;
}

test('compares independent build medians and reports both regressions and gains',()=>{
  const before=[sample(1000),sample(3000)],after=[sample(1000),sample(6000),sample(500)];
  for (const s of after) {
    s.wasmSha256='a'.repeat(64);
    s.loaded.inferenceBatchLimit=4;
    s.timing.rawMs=5;
    s.rules='Chinese-OGS';
  }
  const r=compareWebGPU(before,after);
  assert.equal(r.exact,true);
  assert.equal(r.before.medians.totalMs,2000);
  assert.equal(r.after.medians.totalMs,1000);
  assert.equal(r.searchSpeedup,2);
  assert.equal(r.improvementPct.totalMs,50);
  assert.equal(r.improvementPct.rawMs,-25);
  assert.equal(r.after.medians.vps,1024);
  assert.deepEqual(r.moveInfos,snapshot.moveInfos);
});

test('rejects incomparable environments, mismatched budgets and mixed builds within a group',()=>{
  for (const change of [
    s=>s.sgfSha256='1'.repeat(64),s=>s.modelSha256='2'.repeat(64),s=>s.komi++,s=>s.rules='japanese',
    s=>s.currentPlayer='B',s=>s.requestedRootVisits++,s=>s.rootInfo.visits--,s=>s.device.architecture='other',
    s=>s.browser='other',s=>s.loaded.version++,s=>s.loaded.gpu=false,s=>s.engine='legacy-web'
  ]) {
    const changed=sample();
    change(changed);
    assert.throws(()=>compareWebGPU([sample()],[changed]),/after #1/);
  }
  for (const key of ['workerSha256','glueSha256','wasmSha256']) {
    const changed={...sample(),[key]:'b'.repeat(64)};
    assert.throws(()=>compareWebGPU([sample(),changed],[sample()]),/before #2/);
  }
});

test('fails a single drift in any sample, including tiny output changes and the final PV move',()=>{
  for (const change of [
    s=>s.raw.whiteScoreLead+=1e-12,s=>s.raw.whiteWinrate+=1e-12,
    s=>s.rootInfo.winrate+=1e-12,s=>s.rootInfo.scoreLead+=1e-12,
    s=>s.moveInfos[7].visits++,s=>s.moveInfos[7].winrate+=1e-12,s=>s.moveInfos[7].scoreLead+=1e-12,
    s=>s.moveInfos[7].pv.pop(),s=>s.moveInfos.reverse(),
    s=>{s.moveInfos.reverse().forEach((m,i)=>m.order=i);}
  ]) {
    const changed=sample();
    change(changed);
    assert.throws(()=>compareWebGPU([sample()],[sample(),changed,sample()]),/after #2/);
  }
});

test('does not pass identical but invalid captures',()=>{
  assert.throws(()=>compareWebGPU([],[sample()]));
  for (const change of [
    s=>delete s.raw.whiteWinrate,s=>s.rootInfo.scoreLead=NaN,s=>s.moveInfos.pop(),
    s=>s.moveInfos[0].pv=[],s=>s.moveInfos[7].pv.push('I1'),s=>s.moveInfos[1].move=s.moveInfos[0].move,
    s=>s.device.description='SwiftShader',s=>delete s.browser,s=>delete s.timing,
    s=>s.timing.totalMs=0,s=>s.timing.rawMs=Infinity,s=>s.timing.vps++,s=>s.timing.firstEight=null,
    s=>s.timing.firstEight.ms=1001,s=>s.timing.firstCandidate.visits=400,s=>s.roundSeconds++
  ]) {
    const invalid=sample();
    change(invalid);
    assert.throws(()=>compareWebGPU([invalid],[invalid]),/before #1/);
  }
});

test('offline report accepts repeated options, emits JSON or Markdown and rejects bad data',t=>{
  const folder=mkdtempSync(join(tmpdir(),'nightygo-ab-'));
  t.after(()=>rmSync(folder,{recursive:true,force:true}));
  const [a,b,c]=['a','b','c'].map(name=>join(folder,name+'.json'));
  writeFileSync(a,JSON.stringify(sample(2000)));
  writeFileSync(b,JSON.stringify(sample(3000)));
  writeFileSync(c,JSON.stringify(sample(1000)));
  const json=generateReport(['--before',a,'--before',b,'--after',c,'--json']);
  assert.equal(JSON.parse(json).searchSpeedup,2.5);
  assert.match(generateReport(['--before',a,'--after',c]),/2\.000×/);
  assert.throws(()=>generateReport(['--before',a,'--after',a]),/重複/);
  const changed=sample();
  changed.moveInfos[7].pv.pop();
  writeFileSync(c,JSON.stringify(changed));
  assert.throws(()=>generateReport(['--before',a,'--after',c]),/after #1/);
});
