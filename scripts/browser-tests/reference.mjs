// Verify the production network and worker against independently evaluated native KataGo positions.
// Run against a site which serves the downloadable networks under assets/models/.
// Pass --webgpu (hardware) or --swiftshader to also compare all 16 GPU batch slots with single-leaf inference.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
import {fileURLToPath} from 'node:url';

const url = process.argv[2] || 'http://127.0.0.1:8000/';
const line = 'Q17 O17 P17 O16 R16 P16 D16 K16 Q3 D3 Q5 P4 P5 P3 R3 R2 O5 Q2 R14 L4 N3'.split(' ');
// KataGo 1.18.1 OpenCL FP32, kata-raw-nn 0, no randomized symmetry, Chinese-OGS, komi 6.5.
// Each pair is White's win probability and lead in points for the 21-stone board, then Q4 and Q16.
const references = {
  'kata1-tf3-b10c512-s3203M-d5937M.bin.gz': [[.309533,-1.418],[.290967,-1.890],[.177607,-3.332]],
  'kata1-tf3-b11c768-s12502M-d6619M.bin.gz': [[.246441,-1.577],[.110139,-4.001],[.108664,-3.839]],
};

const softwareGpu = process.argv.includes('--swiftshader');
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
    const results = await page.evaluate(async ({model, line, gpu}) => {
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
        const results = [];
        for (const sequence of [line, [...line, 'Q4'], [...line, 'Q16']]) {
          const moves = sequence.map((point, i) => ({
            color:i % 2 + 1, loc:(19 - Number(point.slice(1))) * 19 + 'ABCDEFGHJKLMNOPQRST'.indexOf(point[0]),
          }));
          const toPlay = sequence.length % 2 + 1;
          const result = await request('analyze', {moves, toPlay, komi:6.5, rules:'Chinese-OGS'});
          results.push([result.whiteWinrate, result.winrate, result.value[4]]);
          if (sequence === line && gpu) {
            const differences = await request('referenceBatch', {moves});
            if (!differences.every(delta => Number.isFinite(delta) && delta < .04)) {
              throw Error(model+' changed policy/value outputs when batching 16 leaves: '+differences);
            }
          }
        }
        return results;
      } finally {
        worker.terminate();
      }
    }, {model,line,gpu});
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
