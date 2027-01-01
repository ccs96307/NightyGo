// Offline gate for candidate-ranks.mjs. Only timings are aggregated, never search results.
import assert from 'node:assert/strict';
import {readFileSync,realpathSync} from 'node:fs';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {orderedEight} from './candidate-report.mjs';
import {canonicalRules} from './parity-fixture.mjs';

const positiveInt=n=>Number.isSafeInteger(n)&&n>0;
const probability=n=>Number.isFinite(n)&&n>=0&&n<=1;
const metrics={workerLoadMs:'引擎載入 (ms)',rawMs:'取得原始推論 (ms)',
  firstCandidateMs:'首個候選 (ms)',firstEightMs:'首次出齊八手 (ms)',totalMs:'完整搜尋 (ms)',vps:'每秒訪問數'};

function validate(s) {
  const {device,loaded,raw,rootInfo:root,moveInfos,timing:t}=s;
  assert.equal(s.engine,'web');
  assert.equal(s.childVisits,'shared tree child visits');
  for (const key of ['sgfSha256','modelSha256','workerSha256','glueSha256','wasmSha256'])
    assert.match(s[key],/^[0-9a-f]{64}$/,key+' 無效');
  assert.match(s.browser,/\S/,'缺少瀏覽器版本');
  assert.equal(device.backend,'WebGPU');
  assert.equal(loaded.gpu,true);
  for (const key of ['vendor','architecture','device','description']) assert.equal(typeof device[key],'string',key);
  const gpu=[device.vendor,device.architecture,device.device,device.description].join(' ');
  assert.match(gpu,/\S/,'無法辨識 GPU');
  assert.doesNotMatch(gpu,/swiftshader|llvmpipe/i,'軟體轉譯不適用');
  assert.ok(positiveInt(loaded.version)&&positiveInt(loaded.inferenceBatchLimit),'模型版本或批次上限無效');
  assert.ok(Number.isFinite(s.komi)&&['W','B'].includes(s.currentPlayer),'貼目或輪次無效');
  assert.ok(positiveInt(root.visits)&&root.visits===s.requestedRootVisits,'根節點搜尋次數不符');
  assert.ok(probability(raw.whiteWinrate)&&Number.isFinite(raw.whiteScoreLead),'raw 數值無效');
  assert.ok(probability(root.winrate)&&Number.isFinite(root.scoreLead),'根節點數值無效');
  assert.ok(Array.isArray(moveInfos)&&moveInfos.length===8,'需要八手候選');
  orderedEight(s);
  for (const [i,c] of moveInfos.entries()) {
    assert.equal(c.order,i,'候選順序錯誤');
    assert.ok(positiveInt(c.visits)&&c.visits<=root.visits,c.move+' 訪問數無效');
    assert.ok(Array.isArray(c.pv)&&c.pv[0]===c.move,c.move+' 缺少完整變化');
    for (const move of c.pv) assert.match(move,/^(pass|[A-HJ-T](?:[1-9]|1[0-9]))$/,'PV 座標無效');
  }
  assert.ok(t,'缺少 timing，請重新取樣');
  const first=t.firstCandidate,eight=t.firstEight;
  assert.ok(positiveInt(first?.count)&&first.count<=8&&eight?.count===8,'缺少首手或八手時間');
  assert.ok(positiveInt(first.visits)&&positiveInt(eight.visits)&&first.visits<=eight.visits&&eight.visits<=root.visits,
    '時間取樣的訪問數無效');
  const times={workerLoadMs:t.workerLoadMs,rawMs:t.rawMs,firstCandidateMs:first.ms,firstEightMs:eight.ms,
    totalMs:t.totalMs,vps:t.vps};
  for (const [key,n] of Object.entries(times)) assert.ok(Number.isFinite(n)&&n>0,key+' 無效');
  assert.ok(first.ms<=eight.ms&&eight.ms<=t.totalMs,'時間順序錯誤');
  assert.ok(Math.abs(t.vps*t.totalMs/(root.visits*1000)-1)<1e-9,'吞吐量與總時間不符');
  assert.ok(Number.isFinite(s.roundSeconds)&&Math.abs(s.roundSeconds*1000/t.totalMs-1)<1e-9,'秒數與總時間不符');
  return times;
}

function median(values) {
  const sorted=values.sort((a,b)=>a-b), mid=Math.floor(values.length/2);
  return values.length%2 ? sorted[mid] : (sorted[mid-1]+sorted[mid])/2;
}

export function compareWebGPU(before,after) {
  assert.ok(before.length&&after.length,'前後至少各需一次測量');
  const reference=before[0];
  function group(name,runs) {
    const {workerSha256,glueSha256,wasmSha256,loaded}=runs[0];
    const samples=runs.map((s,i)=>{
      try {
        const times=validate(s);
        for (const key of ['workerSha256','glueSha256','wasmSha256','loaded'])
          assert.deepEqual(s[key],runs[0][key],'同組混用不同版本或設定：'+key);
        for (const key of ['sgfSha256','modelSha256','komi','currentPlayer','requestedRootVisits','device','browser'])
          assert.deepEqual(s[key],reference[key],key+' 不一致');
        assert.equal(s.loaded.version,reference.loaded.version,'模型版本不同');
        assert.equal(canonicalRules(s.rules),canonicalRules(reference.rules),'規則不同');
        assert.deepEqual(s.raw,reference.raw);
        assert.deepEqual(s.rootInfo,reference.rootInfo);
        for (const [j,c] of s.moveInfos.entries()) {
          const key='候選 #'+(j+1);
          assert.deepEqual({[key]:c},{[key]:reference.moveInfos[j]});
        }
        return times;
      } catch (error) {
        throw Error(name+' #'+(i+1)+'：'+error.message);
      }
    });
    const medians=Object.fromEntries(Object.keys(metrics).map(k=>[k,median(samples.map(s=>s[k]))]));
    return {runs:runs.length,workerSha256,glueSha256,wasmSha256,loaded,medians};
  }
  const a=group('before',before),b=group('after',after);
  const {sgfSha256,modelSha256,device,browser,currentPlayer,komi,rules,raw,rootInfo,moveInfos}=reference;
  const improvementPct=Object.fromEntries(Object.keys(metrics).map(k=>
    [k,(b.medians[k]/a.medians[k]-1)*(k==='vps'?100:-100)]));
  return {sgfSha256,modelSha256,device,browser,currentPlayer,komi,rules,before:a,after:b,
    improvementPct,searchSpeedup:a.medians.totalMs/b.medians.totalMs,exact:true,raw,rootInfo,moveInfos};
}

function markdown(r) {
  const {before:a,after:b,device:d,rootInfo:root}=r;
  const lines=['## WebGPU A/B：準確度通過（逐筆完全相同）','',
    'SGF SHA-256：`'+r.sgfSha256+'`  ','模型 SHA-256：`'+r.modelSha256+'`  ',
    'Chrome '+r.browser+' · '+[d.vendor,d.architecture,d.device,d.description].filter(Boolean).join(' ')+
    ' · 貼目 '+r.komi+' · '+canonicalRules(r.rules)+' · '+root.visits+' 次根節點訪問  ',
    '樣本數 '+a.runs+' → '+b.runs+' · 批次上限 '+a.loaded.inferenceBatchLimit+' → '+b.loaded.inferenceBatchLimit+
    ' · 搜尋速度 **'+r.searchSpeedup.toFixed(3)+'×**','','| 中位數 | 優化前 | 優化後 | 改善率 |','|---|---:|---:|---:|'];
  for (const [key,label] of Object.entries(metrics))
    lines.push('| '+[label,a.medians[key].toFixed(2),b.medians[key].toFixed(2),r.improvementPct[key].toFixed(2)+'%'].join(' | ')+' |');
  const pct=n=>(n*100).toFixed(5)+'%';
  lines.push('','原始推論（白方）：'+pct(r.raw.whiteWinrate)+'，目差 '+r.raw.whiteScoreLead+'。  ',
    '根節點（'+(r.currentPlayer==='W'?'白':'黑')+'方）：'+pct(root.winrate)+'，目差 '+root.scoreLead+'。','',
    '| 排名 | 選點 | 訪問數 | 行棋方勝率 | 目差 | PV |','|---:|---|---:|---:|---:|---|');
  for (const c of r.moveInfos)
    lines.push('| '+[c.order+1,c.move,c.visits,pct(c.winrate),c.scoreLead,c.pv.join(' ')].join(' | ')+' |');
  return lines.join('\n');
}

export function generateReport(args) {
  const paths={type:'string',multiple:true};
  const {values:{before,after,json}}=parseArgs({args,options:{before:paths,after:paths,json:{type:'boolean'}}});
  if (!before||!after) throw Error('用法：node scripts/browser-tests/webgpu-ab.mjs --before a.json --after b.json [--json]');
  const seen=new Set();
  function read(path) {
    const file=realpathSync(path);
    assert.ok(!seen.has(file),'不可重複計入同一份檔案：'+path);
    seen.add(file);
    return JSON.parse(readFileSync(file,'utf8'));
  }
  const report=compareWebGPU(before.map(read),after.map(read));
  return json?JSON.stringify(report,null,2):markdown(report);
}

if (process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  try {
    console.log(generateReport(process.argv.slice(2)));
  } catch (error) {
    console.error('WebGPU A/B 未通過：'+error.message);
    process.exitCode=1;
  }
}
