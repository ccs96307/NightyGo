// Capture a cold, visit-bounded search through the site's production worker.
// Local runs stream the supplied network over loopback. HTTPS runs verify
// the model served by the site itself.
import assert from 'node:assert/strict';
import {createReadStream} from 'node:fs';
import http from 'node:http';
import {createHash} from 'node:crypto';
import {basename} from 'node:path';
import {parseArgs} from 'node:util';
import {chromium} from 'playwright-core';
import {requestGpuAdapter} from '../../web/gpu-probe.js';
import {b6,b11,readPosition,canonicalRules} from './parity-fixture.mjs';

const {values} = parseArgs({options:{
  url:{type:'string',default:'http://127.0.0.1:8000/'}, model:{type:'string'},
  visits:{type:'string',default:'1024'}, legacy:{type:'boolean'}, cpu:{type:'boolean'},
  sgf:{type:'string'}, 'legacy-probe-visits':{type:'string',default:'32'},
}});
if (!values.model) throw Error('Use --model /path/to/kata1-tf3-b11c768-s12502M-d6619M.bin.gz');
const visits=Number(values.visits), probe=Number(values['legacy-probe-visits']);
assert.ok(Number.isSafeInteger(visits)&&visits>0);
if (values.legacy) assert.ok(Number.isSafeInteger(probe)&&probe>0&&probe<=visits);
const sha = createHash('sha256');
for await (const chunk of createReadStream(values.model)) sha.update(chunk);
const modelSha256 = sha.digest('hex');
assert.ok([b6,b11].includes(modelSha256),'Unexpected weights; supply the official B11 or B6 network');
const position = await readPosition(values.sgf), reference = await readPosition();
const {sgfSha256,size,moves,toPlay,komi,rules,handicap} = position;
const checkRaw = modelSha256===b11 && size===reference.size && toPlay===reference.toPlay &&
  komi===reference.komi && canonicalRules(rules)===canonicalRules(reference.rules) && JSON.stringify(moves)===JSON.stringify(reference.moves);
const served = !values.url.startsWith('https:');
let modelServer;
let modelUrl = new URL('assets/models/'+basename(values.model),values.url).href;
if (served) {
  modelServer = http.createServer((req,res) => {
    res.writeHead(200,{'Content-Type':'application/octet-stream','Access-Control-Allow-Origin':'*'});
    createReadStream(values.model).pipe(res);
  });
  await new Promise(resolve => modelServer.listen(0,'127.0.0.1',resolve));
  modelUrl = 'http://127.0.0.1:'+modelServer.address().port+'/model';
}
const browser=await chromium.launch({headless:true,channel:'chrome',args:values.cpu?
  ['--disable-gpu','--disable-unsafe-webgpu']:
  ['--enable-unsafe-webgpu','--ignore-gpu-blocklist','--enable-features=Vulkan','--use-angle=vulkan','--disable-vulkan-surface']});
try {
  const page=await browser.newPage({serviceWorkers:'block'});
  page.on('console',msg=>{if(msg.type()==='error')console.error('Chrome:',msg.text());});
  await page.exposeFunction('report',message=>console.error(message));
  await page.goto(values.url);
  // Run the same retry policy even against earlier deployments without gpu-probe.js.
  const device = values.cpu ? {backend:'WASM CPU'} : await requestGpuAdapter({
    requestAdapter: options => page.evaluate(async options => {
      const adapter = await navigator.gpu?.requestAdapter(options);
      if (!adapter || adapter.info.isFallbackAdapter || /swiftshader|llvmpipe/i.test(adapter.info.description)) return null;
      const {vendor, architecture, device, description} = adapter.info;
      return {backend:'WebGPU', vendor, architecture, device, description};
    }, options),
  });
  if (!device) throw Error('A hardware WebGPU adapter is required');
  const result=await page.evaluate(async args=>{
    const {cpu,legacy,probe,visits,moves,toPlay,komi,size,rules}=args;
    const sourceHash=async path=>{
      const response=await fetch(path,{cache:'no-store'});if(!response.ok)throw Error(path+' '+response.status);
      const bytes=await crypto.subtle.digest('SHA-256',await response.arrayBuffer());
      return [...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,'0')).join('');
    };
    const [workerSha256,glueSha256,wasmSha256]=await Promise.all(['engine-worker.js','assets/engine/kataeval.js','assets/engine/kataeval.wasm'].map(sourceHash));
    const device = args.device;
    const worker=new Worker('engine-worker.js');let serial=0;
    function request(type,payload,onMessage){
      return new Promise((resolve,reject)=>{
        const requestId=++serial;
        worker.onerror=e=>reject(Error(e.message));
        worker.onmessage=({data})=>{
          if(data.requestId!==requestId)return;
          if(data.type==='error')reject(Error(data.message));
          else if(data.type===type||data.type==='loaded')resolve(data.result);
          else onMessage?.(data,resolve,reject);
        };
        worker.postMessage({type,requestId,...payload},payload.bytes?[payload.bytes]:[]);
      });
    }
    try {
      const net=await fetch(args.modelUrl);
      if (!net.ok) throw Error('Model HTTP '+net.status);
      const bytes=await net.arrayBuffer();
      const digest=await crypto.subtle.digest('SHA-256',bytes);
      if ([...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,'0')).join('')!==args.modelSha256) throw Error('Served model SHA mismatch');
      await window.report('Verified model bytes, starting engine');
      const loadStart=performance.now();
      const loaded=await request('load',{bytes,size});
      const workerLoadMs=performance.now()-loadStart;
      if (loaded.gpu===cpu) throw Error('Wrong backend: '+JSON.stringify(loaded));
      await window.report('Loaded '+JSON.stringify(device)+' · inference batch '+loaded.inferenceBatchLimit);
      const position={moves,toPlay,komi,rules,handicap:args.handicap}, time=3600000;
      const evalStart=performance.now();
      const initial=await request('analyze',position);
      const rawMs=performance.now()-evalStart;
      if (initial.rulesFallback) throw Error('Unsupported benchmark rules');
      const raw={whiteWinrate:initial.whiteWinrate,whiteScoreLead:initial.value[4]};
      if (args.checkRaw && (Math.abs(raw.whiteWinrate-.246441) >= .001 || Math.abs(raw.whiteScoreLead+1.577) >= .03))
        throw Error('Root neural output diverged from native raw inference: '+JSON.stringify(raw));
      const top=initial.candidates.slice(0,8).map(c=>c.loc);
      // Older releases expose separate root search and equal-budget probes.
      // Warm the same root to visits-probe, then freeze its FIRST complete
      // published round at exactly visits. Do not count probe work as root visits.
      if (legacy&&visits>probe) {
        const warmed=await request('search',{...position,visits:visits-probe,maxSearchTimeMs:time});
        if(warmed.rootVisits!==visits-probe)throw Error('Root warm-up missed the fixed budget: '+warmed.rootVisits);
        await window.report('Root warm-up complete · '+warmed.rootVisits+' visits');
      }
      const seen=new Map();let summary, lastReported=0;
      // Never count model loading, shader compilation or a policy-only
      // evaluation as a tree visit. Use one monotonic clock in this page.
      const timing = {workerLoadMs,rawMs,firstCandidate:null,firstEight:null};
      const started=performance.now();
      const data=await request('analyzeCandidates',{...position,visits:legacy?probe:visits,
        maxSearchTimeMs:time,continuous:legacy,diagnostics:true,includeRootUpdates:true,candidateLocs:top},(msg,resolve,reject)=>{
        if(Number.isFinite(msg.rootVisits) && msg.rootVisits>=lastReported+32) {
          lastReported=msg.rootVisits;
          window.report(lastReported+' root visits');
        }
        if(msg.type==='analysisRoot') {
          summary=msg;
          const count=msg.candidates?.length ?? 0;
          if(count>0) {
            const sample={ms:performance.now()-started,visits:msg.rootVisits,count};
            timing.firstCandidate ??= sample;
            if(count>=8) timing.firstEight ??= sample;
          }
        }
        if(msg.type==='analysisCandidate') seen.set(msg.candidate.loc,msg.candidate);
        if(msg.type==='analysisProgress') window.report('Candidate '+msg.current+'/'+msg.total);
        if(legacy&&msg.type==='analysisRound') {
          if(!summary||summary.rootVisits!==visits) return reject(Error('Incorrect root visit count: '+summary?.rootVisits));
          resolve({...summary,candidates:summary.candidateLocs.map(loc=>seen.get(loc))});
        }
      });
      if(data.rootVisits!==visits)throw Error('Root visits '+data.rootVisits+' did not match '+visits);
      if(data.candidates.length!==8)throw Error('Expected eight candidates, got '+data.candidates.length);
      timing.totalMs=performance.now()-started;
      timing.vps=(legacy ? probe : visits)*1000/timing.totalMs;
      return {device,loaded,workerSha256,glueSha256,wasmSha256,raw,timing,treePrefetch:data.treePrefetch,roundSeconds:timing.totalMs/1000,
        root:{visits:data.rootVisits,winrate:data.rootWinrate,scoreLead:data.rootScoreLead},candidates:data.candidates};
    }finally{worker.terminate();}
  },{device,checkRaw,handicap,modelUrl,modelSha256,moves,toPlay,komi,size,rules,visits,probe,cpu:!!values.cpu,legacy:!!values.legacy});
  const coord=loc=>loc===-1||loc===size*size?'pass':'ABCDEFGHJKLMNOPQRSTUVWXYZ'[loc%size]+(size-Math.floor(loc/size));
  const {root:rootInfo,candidates,...metadata}=result;
  const snapshot={fixture:position.name,sgfSha256,model:basename(values.model),modelSha256,
    source:values.url,browser:browser.version(),engine:values.legacy?'legacy-web':'web',
    requestedRootVisits:visits,childVisits:values.legacy?'independent probes':'shared tree child visits',
    ...(values.legacy?{probeVisits:probe}:{}),rules,komi,currentPlayer:toPlay===1?'B':'W',
    ...metadata,rootInfo,moveInfos:candidates.map((c,order)=>({order,move:coord(c.loc),visits:c.visits,
      winrate:c.winrate,scoreLead:c.scoreLead,pv:c.pv.map(coord)}))};
  console.log(JSON.stringify(snapshot,null,2));
}finally{await browser.close(); modelServer?.close();}
