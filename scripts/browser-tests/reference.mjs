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
const browser = await chromium.launch({channel:'chrome', args});
try {
  const page = await browser.newPage({serviceWorkers:'block'});
  await page.route('**/reference-batch-worker.js', route => route.fulfill({
    path:fileURLToPath(new URL('./reference-batch-worker.js',import.meta.url)), contentType:'text/javascript',
  }));
  await page.goto(url);
  for (const [model, expected] of Object.entries(references)) {
    if (limitsOnly && !model.includes('b11c768')) continue;
    const results = await page.evaluate(async ({model, moves, gpu, limitsOnly}) => {
      const worker = new Worker('reference-batch-worker.js');
      let requestId = 0;
      function request(type, args) {
        return new Promise((resolve, reject) => {
          const id = ++requestId;
          worker.onerror = event => reject(Error(event.message));
          worker.onmessage = ({data}) => {
            if (data.requestId !== id) return;
            if (data.type === 'error') reject(Error(data.message));
            if (data.type === 'loaded' || data.type === type) resolve(data.result);
          };
          worker.postMessage({type, requestId:id, ...args}, args.bytes ? [args.bytes] : []);
        });
      }
      try {
        const network = await fetch('assets/models/' + model);
        if (!network.ok) throw Error(model + ' returned HTTP ' + network.status);
        const loaded = await request('load', {bytes:await network.arrayBuffer(), size:19});
        if (loaded.gpu !== gpu) throw Error('Reference test loaded the wrong backend');
        if (limitsOnly) return loaded.inferenceBatchLimit;
        const results = [], frames = [];
        // Top-left origin, zero-based: Q4 and Q16 are column 15 on rows 15 and 3.
        for (const reply of [null, 15*19+15, 3*19+15]) {
          const sequence = reply === null ? moves : [...moves,{op:2,loc:reply}];
          const toPlay = reply === null ? 2 : 1;
          frames.push({moves:sequence, toPlay});
          const result = await request('analyze', {moves:sequence, toPlay, komi:6.5, rules:'Chinese-OGS'});
          results.push([result.whiteWinrate, result.winrate, result.value[4]]);
          if (reply === null && gpu) {
            const differences = await request('referenceBatch', {moves});
            if (!differences.every(delta => Number.isFinite(delta) && delta < .04)) {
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
        return results;
      } finally {
        worker.terminate();
      }
    }, {model,moves,gpu,limitsOnly});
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
