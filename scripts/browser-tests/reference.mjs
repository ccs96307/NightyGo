// Verify the production network and worker against independently evaluated native KataGo positions.
// Run against a site which serves the downloadable networks under assets/models/.
// Pass --webgpu (hardware) or --swiftshader to also compare all 16 GPU batch slots with single-leaf inference.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
import {fileURLToPath} from 'node:url';
import {readFile} from 'node:fs/promises';
import {parseSgf} from '../../web/sgf-core.js';
import {engineRecord} from '../../web/sgf-position.js';

const url = process.argv[2] || 'http://127.0.0.1:8000/';
const fixture = new URL('./fixtures/candidate-comparison.sgf',import.meta.url);
const [root] = parseSgf(await readFile(fixture,'utf8'));
const nodes = [root];
while (nodes.at(-1).children.length) nodes.push(nodes.at(-1).children[0]);
const moves = engineRecord(nodes);
// KataGo 1.18.1 OpenCL FP32, kata-raw-nn 0, no randomized symmetry, Chinese-OGS, komi 6.5.
// Each pair is White's win probability and lead in points for the 21-stone board, then Q4 and Q16.
const references = {
  'kata1-tf3-b10c512-s3203M-d5937M.bin.gz': [[.309533,-1.418],[.290967,-1.890],[.177607,-3.332]],
  'kata1-tf3-b11c768-s12502M-d6619M.bin.gz': [[.246441,-1.577],[.110139,-4.001],[.108664,-3.839]],
};

const limitsOnly = process.argv.includes('--check-gpu-limit');
const softwareGpu = limitsOnly || process.argv.includes('--swiftshader');
const gpu = softwareGpu || process.argv.includes('--webgpu');
const args = gpu ? ['--enable-unsafe-webgpu','--ignore-gpu-blocklist','--enable-features=Vulkan',
  '--use-angle=vulkan','--disable-vulkan-surface'] : ['--disable-gpu','--disable-unsafe-webgpu'];
if (softwareGpu) args.push('--enable-unsafe-swiftshader','--use-vulkan=swiftshader','--use-angle=swiftshader');
args.push('--mute-audio','--ozone-platform=headless');
const browser = await chromium.launch({channel:'chrome', headless:true, args});
console.log('[reference] Chrome '+browser.version()+' · '+(limitsOnly?'SwiftShader limit':gpu?'GPU':'WASM CPU'));
try {
  for (const [model, expected] of Object.entries(references)) {
    if (limitsOnly && !model.includes('b11c768')) continue;
    // No app launch, IndexedDB restore or background warmup competing with
    // the test. Keep the actual origin, production engine and model URLs.
    const page = await browser.newPage({serviceWorkers:'block'});
    page.on('console', message => {
      if (message.type()==='error' || message.text().startsWith('[reference]'))
        console.error(message.text());
    });
    page.on('pageerror', error => console.error('[reference] page error:', error.message));
    page.on('crash', () => console.error('[reference] renderer crashed:', model));
    page.on('requestfailed', request =>
      console.error('[reference] request failed:', request.url(),request.failure()?.errorText));
    const harness = new URL('reference.html',url).href;
    await page.route(harness, route => route.fulfill({contentType:'text/html',body:'<!doctype html><title>Reference</title><link rel="icon" href="data:,">'}));
    await page.goto(harness);
    await page.unroute(harness);
    if (gpu && !limitsOnly) {
      await page.route('**/reference-batch-worker.js', route => route.fulfill({
        path:fileURLToPath(new URL('./reference-batch-worker.js',import.meta.url)), contentType:'text/javascript',
      }));
    }
    const results = await page.evaluate(async ({model, moves, gpu, limitsOnly}) => {
      const log = text => console.info('[reference] '+model+' · '+text);
      // Only retry transport errors: a bad model, backend or inference must
      // fail the gate on its first occurrence. Include reading the response
      // body in the deadline, not just opening the connection.
      async function download() {
        for (let attempt=1; ; ++attempt) {
          const start = performance.now();
          let status;
          try {
            log('download attempt '+attempt+'/3');
            const response = await fetch('assets/models/'+model, {
              cache:'no-store', signal:AbortSignal.timeout(90000),
            });
            status = response.status;
            if (!response.ok) throw Error('HTTP '+status);
            const bytes = await response.arrayBuffer();
            if (!bytes.byteLength) throw Error('empty response');
            log(bytes.byteLength+' compressed bytes in '+Math.round(performance.now()-start)+' ms');
            return bytes;
          } catch (error) {
            const transient = !status || status===408 || status===429 || status>=500 ||
              (status===200 && ['AbortError','TimeoutError','TypeError'].includes(error.name));
            if (!transient || attempt===3) throw Error(model+' download failed: '+error);
            log('retrying transport failure: '+error);
            await new Promise(resolve => setTimeout(resolve,500*attempt));
          }
        }
      }
      const bytes = await download();
      const worker = new Worker(gpu && !limitsOnly ? 'reference-batch-worker.js' : 'engine-worker.js');
      let requestId = 0;
      async function request(type, args) {
        const id = ++requestId, label = '#'+id+' '+type;
        const timeoutMs = ['referenceBatch','reviewBatch'].includes(type) ? 300000 : 150000;
        const start = performance.now();
        let timer;
        log('starting '+label);
        const heartbeat = setInterval(() => log(label+' still waiting '+Math.round((performance.now()-start)/1000)+'s'),20000);
        try {
          const result = await new Promise((resolve,reject) => {
            const fail = reason => reject(Error(model+' '+label+': '+reason));
            timer = setTimeout(() => fail('worker timed out after '+timeoutMs/1000+'s'), timeoutMs);
            worker.onerror = event => fail(event.message+' at '+event.filename+':'+event.lineno);
            worker.onmessageerror = () => fail('unreadable worker response');
            worker.onmessage = ({data}) => {
              if (data.requestId !== id) return;
              if (data.type === 'error') fail(data.message);
              else if (data.type === 'progress') log(label+' '+data.stage);
              else if (data.type === (type==='load'?'loaded':type)) resolve(data.result);
            };
            worker.postMessage({type, requestId:id, ...args}, args.bytes ? [args.bytes] : []);
          });
          log(label+' finished in '+Math.round(performance.now()-start)+' ms');
          return result;
        } finally {
          clearTimeout(timer);
          clearInterval(heartbeat);
        }
      }
      try {
        const loaded = await request('load', {bytes, size:19});
        log('backend '+JSON.stringify(loaded));
        if (loaded.gpu !== gpu) throw Error('Reference test loaded the wrong backend');
        if (limitsOnly) return loaded.inferenceBatchLimit;
        const results = [], frames = [];
        // Top-left origin, zero-based: Q4 and Q16 are column 15 on rows 15 and 3.
        for (const reply of [null, 15*19+15, 3*19+15]) {
          const sequence = reply === null ? moves : [...moves,{op:2,loc:reply}];
          const toPlay = reply === null ? 2 : 1;
          frames.push({moves:sequence, toPlay});
          const result = await request('analyze', {moves:sequence, toPlay, komi:6.5, rules:'Chinese-OGS'});
          if (result.rulesFallback) throw Error('Unexpected rules fallback: '+result.rulesFallback);
          results.push([result.whiteWinrate, result.winrate, result.value[4]]);
          if (reply === null && gpu) {
            const differences = await request('referenceBatch', {moves});
            if (differences.length !== 16 || !differences.every(delta => Number.isFinite(delta) && delta < .04)) {
              throw Error(model+' changed policy/value outputs when batching 16 leaves: '+differences);
            }
          }
        }
        // Include a fourth (repeated) row to exercise the tail and check
        // that the selected board's history did not leak into the batch.
        const review = await request('reviewBatch', {
          frames:[...frames, frames[0]], komi:6.5, rules:'Chinese-OGS',
        });
        if (review.length !== 4 || review.some(({whiteWinrate,rulesFallback},i) =>
          rulesFallback || !(Math.abs(whiteWinrate-results[i%3][0]) < .0001))) {
          throw Error(model+' review differed from single-position inference: '+JSON.stringify(review));
        }
        if (loaded.reviewWidth === 8) {
          const eight = await request('reviewBatch', {
            frames:Array.from({length:8},(_,i)=>frames[i%3]), komi:6.5, rules:'Chinese-OGS',
          });
          if (eight.length !== 8 || eight.some(({whiteWinrate,rulesFallback},i) =>
              rulesFallback || whiteWinrate !== results[i%3][0])) {
            throw Error(model+' B8 review not identical to single-position results');
          }
          log('B8 review matched every single-position rate exactly');
        }
        return results;
      } finally {
        worker.terminate();
      }
    }, {model,moves,gpu,limitsOnly}).finally(() => page.close());
    if (limitsOnly) {
      assert.equal(results,1,'The strong model must split large WebGPU leaf batches');
      console.log('PASS strong WebGPU model batch limit',results);
      continue;
    }
    for (const [i,[white,mover,lead]] of results.entries()) {
      const [expectedWhite,expectedLead] = expected[i];
      const expectedMover = i === 0 ? expectedWhite : 1 - expectedWhite;
      assert.ok(Math.abs(white-expectedWhite) < .001, model+' white win rate at position '+i+': '+white);
      assert.ok(Math.abs(mover-expectedMover) < .001, model+' mover win rate at position '+i+': '+mover);
      assert.ok(Math.abs(lead-expectedLead) < .03, model+' score lead at position '+i+': '+lead);
    }
    console.log('PASS native KataGo reference for', model, results);
  }
} finally {
  await browser.close();
}
