// node scripts/browser-tests/tree-pair.mjs --url http://127.0.0.1:8000/ --model MODEL.bin.gz [--visits 32]
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {chromium} from 'playwright-core';
import {b11,readPosition} from './parity-fixture.mjs';

const {values}=parseArgs({options:{
  model:{type:'string'},url:{type:'string',default:'http://127.0.0.1:8000/'},visits:{type:'string',default:'32'}
}});
const url=new URL(values.url),visits=Number(values.visits);
assert.ok(url.protocol==='http:'&&['localhost','127.0.0.1','[::1]'].includes(url.hostname),'Use a loopback HTTP site');
assert.ok(values.model,'Supply --model with the official B11 network');
assert.ok(Number.isSafeInteger(visits)&&visits>=8&&visits<=1024,'Use 8–1024 visits per stage');
const local=file=>fileURLToPath(new URL(file,import.meta.url));
const position=await readPosition(local('fixtures/candidate-comparison-katrain.sgf'));
assert.equal(position.moves.length,21);
const browser=await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true,args:[
  '--mute-audio','--ozone-platform=headless','--enable-unsafe-webgpu','--ignore-gpu-blocklist',
  '--enable-features=Vulkan','--use-angle=vulkan','--disable-vulkan-surface'
]});
try {
  const page=await browser.newPage({serviceWorkers:'block'});
  const harness=new URL('tree-pair.html',url).href;
  await page.route(harness,route=>route.fulfill({contentType:'text/html',body:'<input type="file">'}));
  await page.route('**/tree-pair-worker.js',route=>route.fulfill({
    path:local('tree-pair-worker.js'),contentType:'text/javascript'
  }));
  await page.goto(harness);
  // A local File handle avoids uploading weights or exposing a model HTTP endpoint.
  await page.setInputFiles('input',resolve(values.model));
  async function capture(enabled) {
    console.error('Cold WebGPU worker · prefetch '+(enabled?'on':'off'));
    return page.evaluate(async args=>{
      const worker=new Worker('tree-pair-worker.js');
      let timer;
      try {
        return await new Promise((resolve,reject)=>{
          timer=setTimeout(()=>reject(Error('Tree parity timeout')),300000);
          worker.onerror=e=>reject(Error(e.message));
          worker.onmessage=({data})=>data.error?reject(Error(data.error)):resolve(data.result);
          worker.postMessage({...args,file:document.querySelector('input').files[0]});
        });
      } finally {
        clearTimeout(timer);
        worker.terminate();
      }
    },{enabled,visits,position,modelSha256:b11});
  }
  const off=await capture(false),on=await capture(true);
  assert.deepEqual(on.gpu,off.gpu);
  const stages=['sgf','child','rules','reset'].map((name,i)=>{
    const a=off.stages[i],b=on.stages[i];
    assert.equal(a.name,name);assert.equal(b.name,name);
    assert.equal(a.retained,b.retained);
    assert.equal(a.frames.length,visits);assert.equal(b.frames.length,visits);
    assert.ok(!a.stats.enabled&&a.stats.pairs===0&&a.stats.hits===0);
    assert.ok(b.stats.enabled&&!b.stats.rejected,JSON.stringify(b.stats));
    const digest=createHash('sha256');
    for (let n=0;n<visits;n++) {
      const frame=a.frames[n];
      if (frame!==b.frames[n]) {
        console.error(name+' diverged on added visit '+(n+1));
        assert.deepEqual(JSON.parse(b.frames[n]),JSON.parse(frame));
      }
      digest.update(frame+'\n');
    }
    return {name,retained:a.retained,best:a.best,off:a.stats,on:b.stats,snapshotsSha256:digest.digest('hex')};
  });
  const stats=stages.at(-1).on;
  assert.ok(stats.verified&&stats.pairs>0&&stats.hits>0,'No verified prefetch hits: '+JSON.stringify(stats));
  console.log(JSON.stringify({exact:true,modelSha256:b11,sgfSha256:position.sgfSha256,browser:browser.version(),
    gpu:on.gpu,visitsPerStage:visits,comparedSnapshots:visits*stages.length,stages},null,2));
} finally {
  await browser.close();
}
