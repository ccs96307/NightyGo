// Compare the complete top eight at a pinned position and root visit count.
// A native capture directory contains command.json, request.json and the final
// result.json returned by KataGo's analysis protocol.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {readFile,stat,writeFile} from 'node:fs/promises';
import {parseArgs} from 'node:util';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {b6,b11,readPosition,canonicalRules} from './parity-fixture.mjs';

const read=async path=>JSON.parse(await readFile(path,'utf8'));
const probability=v=>Number.isFinite(v)&&v>=0&&v<=1;
export function orderedEight(snapshot) {
  const moves=[...snapshot.moveInfos].sort((a,b)=>a.order-b.order).slice(0,8);
  assert.equal(moves.length,8,'Reference comparison needs all eight candidates');
  assert.equal(new Set(moves.map(c=>c.move)).size,8,'Duplicate candidate');
  for(const [i,c] of moves.entries()) {
    assert.equal(c.order,i,'Missing order in top eight');
    assert.ok(/^(pass|[A-HJ-T](?:[1-9]|1[0-9]))$/.test(c.move),'Invalid coordinate');
    assert.ok(Number.isSafeInteger(c.visits)&&c.visits>=0&&probability(c.winrate)&&Number.isFinite(c.scoreLead),'Invalid candidate metrics for '+c.move);
  }
  return moves;
}

export function compare(native,web) {
  for(const key of ['sgfSha256','modelSha256','currentPlayer','komi']) assert.equal(native[key],web[key],key+' mismatch');
  assert.equal(canonicalRules(native.rules),canonicalRules(web.rules),'Rules mismatch');
  assert.equal(native.rootInfo.visits,web.rootInfo.visits,'Root visit mismatch');
  for(const s of [native,web]) assert.ok(probability(s.rootInfo.winrate)&&Number.isFinite(s.rootInfo.scoreLead),'Invalid root metrics');
  const ranked=s=>new Map(orderedEight(s).map(c=>[c.move,{...c,rank:c.order+1}]));
  const n=ranked(native),w=ranked(web);
  const rows=[...new Set([...n.keys(),...w.keys()])].map(move=>{
    const a=n.get(move), b=w.get(move);
    return {move,native:a??null,web:b??null,
      rankDelta:a&&b?b.rank-a.rank:null,winDeltaPp:a&&b?100*(b.winrate-a.winrate):null,
      leadDelta:a&&b?b.scoreLead-a.scoreLead:null};
  });
  const both=rows.filter(c=>c.native&&c.web);
  const mean=key=>both.length?both.reduce((sum,r)=>sum+Math.abs(r[key]),0)/both.length:null;
  return {rows,overlap:both.length,union:rows.length,top1:[...n.keys()][0]===[...w.keys()][0],
    rankMAE:mean('rankDelta'),winMAE:mean('winDeltaPp'),leadMAE:mean('leadDelta'),
    rootWinDeltaPp:100*(web.rootInfo.winrate-native.rootInfo.winrate),rootLeadDelta:web.rootInfo.scoreLead-native.rootInfo.scoreLead};
}

export function checkThresholds(result, {minOverlap, exactRank, maxWinrateDeltaPp, maxLeadDelta}) {
  if (minOverlap !== undefined) {
    const n = Number(minOverlap);
    assert.ok(Number.isSafeInteger(n) && n >= 0 && n <= 8,'Invalid minimum overlap');
    assert.ok(result.overlap >= n,'Expected at least '+n+' shared moves, got '+result.overlap);
  }
  if (exactRank) {
    assert.equal(result.overlap,8,'A candidate is missing from the top eight');
    for (const r of result.rows) assert.equal(r.rankDelta,0,'Rank mismatch at '+r.move);
  }
  for (const [key,limit] of [['winDeltaPp',maxWinrateDeltaPp],['leadDelta',maxLeadDelta]]) {
    if (limit === undefined) continue;
    const n = Number(limit);
    assert.ok(Number.isFinite(n) && n >= 0,'Invalid limit for '+key);
    assert.ok(result.overlap>0,'No shared moves for '+key);
    for (const r of result.rows.filter(row=>row[key]!==null))
      assert.ok(Math.abs(r[key])<=n,r.move+' '+key+' '+r[key]+' exceeds '+n);
  }
}

async function nativeCapture(directory,sgf) {
  const req=await read(join(directory,'request.json')), raw=await read(join(directory,'result.json'));
  const command=await read(join(directory,'command.json'));
  const modelIndex=command.indexOf('-model');
  assert.ok(modelIndex>=0&&command[modelIndex+1],'Missing model argument');
  const hash=createHash('sha256');
  for await (const c of createReadStream(command[modelIndex+1])) hash.update(c);
  const modelSha256=hash.digest('hex');
  assert.ok([b6,b11].includes(modelSha256),'Unexpected native weights');
  const position = await readPosition(sgf), {size,toPlay,komi,rules,sgfSha256}=position;
  const moves = position.moves;
  assert.ok(moves.every(m=>m.color), 'Native import expects an ordinary sequence of played moves');
  const coords = 'ABCDEFGHJKLMNOPQRSTUVWXYZ';
  assert.deepEqual(req.moves,moves.map(({color,loc})=>[color===1?'B':'W',loc<0?'pass':coords[loc%size]+(size-Math.floor(loc/size))]));
  assert.deepEqual(req.initialStones??[],[]);assert.equal(req.boardXSize,size);assert.equal(req.boardYSize,size);
  assert.equal(req.komi,komi);assert.equal(canonicalRules(req.rules),canonicalRules(rules));
  const mover=toPlay===1?'B':'W';
  assert.equal(raw.turnNumber,moves.length);assert.equal(raw.rootInfo.currentPlayer,mover);assert.equal(raw.isDuringSearch,false);
  assert.equal(raw.rootInfo.visits,req.maxVisits);
  const perspective=req.overrideSettings?.reportAnalysisWinratesAs?.toUpperCase();
  assert.ok(['BLACK','WHITE','SIDETOMOVE'].includes(perspective),'Set explicit reportAnalysisWinratesAs in native query');
  const flip=(perspective==='BLACK' && mover==='W') || (perspective==='WHITE' && mover==='B');
  const normalize=c=>({winrate:flip?1-c.winrate:c.winrate,scoreLead:flip?-c.scoreLead:c.scoreLead,visits:c.visits});
  return {engine:'native',modelSha256,sgfSha256,rules:req.rules,komi:req.komi,currentPlayer:mover,
    sourcePerspective:perspective,rawResultSha256:createHash('sha256').update(await readFile(join(directory,'result.json'))).digest('hex'),
    childVisits:'shared tree child visits',requestedRootVisits:req.maxVisits,searchSettings:req.overrideSettings,
    rootInfo:normalize(raw.rootInfo),
    moveInfos:orderedEight(raw).map(c=>({order:c.order,move:c.move,...normalize(c),pv:c.pv}))};
}

function markdown(title,native,web,data) {
  const num=(n,digits=2)=>n==null?'—':n.toFixed(digits);
  const delta=(n,digits=2)=>n==null?'—':(n>0?'+':'')+n.toFixed(digits);
  const cell=(r,k)=>r?String(r[k]):'—';
  const lines=['## '+title,'',
    (web.currentPlayer==='W'?'White':'Black')+' to play · '+canonicalRules(web.rules)+' · komi '+web.komi+' · '+web.rootInfo.visits+' root visits.',
    '', 'Shared moves **'+data.overlap+'/8** across '+data.union+' distinct moves. First choice '+(data.top1?'matches.':'differs.'),
    'Absolute differences over shared moves ('+data.overlap+' pairs) average '+num(data.rankMAE)+' ranks, '+num(data.winMAE)+' percentage points and '+num(data.leadMAE)+' points.',
    'Root win-rate difference is '+delta(data.rootWinDeltaPp)+' pp and score-lead difference is '+delta(data.rootLeadDelta)+' points. All deltas are web minus native.',
    '', 'Native values are shared tree child visits. Web child visits are '+web.childVisits+'. A dash indicates absence from that top eight.',
    '', '| Move | Native rank | Web rank | Δ rank | Native visits | Web visits | Native mover % | Web mover % | Δ pp | Native lead | Web lead | Δ lead |',
    '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|'];
  for(const r of data.rows) {
    const a=r.native,b=r.web;
    lines.push('| '+[r.move,cell(a,'rank'),cell(b,'rank'),delta(r.rankDelta,0),cell(a,'visits'),cell(b,'visits'),
      num(a&&100*a.winrate),num(b&&100*b.winrate),delta(r.winDeltaPp),num(a?.scoreLead),num(b?.scoreLead),delta(r.leadDelta)].join(' | ')+' |');
  }
  return lines.join('\n');
}

async function main() {
  const {values} = parseArgs({options:{native:{type:'string'},sgf:{type:'string'},web:{type:'string'},before:{type:'string'},
    'freeze-native':{type:'string'},json:{type:'boolean'},'min-overlap':{type:'string'},'exact-rank':{type:'boolean'},
    'max-winrate-delta-pp':{type:'string'},'max-lead-delta':{type:'string'}}});
  if(!values.native||!values.web) throw Error('Use --native capture-dir-or-snapshot --web web.json [--before previous.json] [--json]');
  const native=(await stat(values.native)).isDirectory()?await nativeCapture(values.native,values.sgf):await read(values.native);
  const web=await read(values.web), result=compare(native,web);
  if(values['freeze-native'])await writeFile(values['freeze-native'],JSON.stringify(native,null,2)+'\n');
  const before=values.before?await read(values.before):null;
  const old=before?compare(native,before):null;
  if(values.json)console.log(JSON.stringify({current:result,previous:old},null,2));
  else console.log([...(before?[markdown('Previous web search',native,before,old)]:[]),markdown('Web search',native,web,result)].join('\n\n'));
  checkThresholds(result,{minOverlap:values['min-overlap'],exactRank:values['exact-rank'],
    maxWinrateDeltaPp:values['max-winrate-delta-pp'],maxLeadDelta:values['max-lead-delta']});
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url))await main();
