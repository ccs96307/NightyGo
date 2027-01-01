// Start a loopback HTTP server for web/, then:
// node scripts/browser-tests/tree-matrix.mjs --model MODEL.bin.gz [--visits 24]
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {chromium} from 'playwright-core';
import {b11} from './parity-fixture.mjs';
import {regressionPositions, compareFrames} from './tree-sgf.mjs';

const {values} = parseArgs({options:{
  model:{type:'string'}, url:{type:'string', default:'http://127.0.0.1:8000/'},
  visits:{type:'string', default:'24'},
}});
const visits = Number(values.visits), url = new URL(values.url);
assert.ok(values.model, 'Supply --model with the official B11 network');
assert.ok(Number.isSafeInteger(visits) && visits >= 8 && visits <= 256, 'Use 8–256 visits per fixture');
assert.ok(url.protocol === 'http:' && ['localhost','127.0.0.1','[::1]'].includes(url.hostname),
  'Use a loopback HTTP server');
const positions = await regressionPositions();
const modes = {serial:0, B2:2, B4:4, B8:8, auto:-1};
const browser = await chromium.launch({channel:'chrome', headless:true, chromiumSandbox:true, args:[
  '--mute-audio','--ozone-platform=headless','--enable-unsafe-webgpu','--ignore-gpu-blocklist',
  '--enable-features=Vulkan','--use-angle=vulkan','--disable-vulkan-surface',
]});
try {
  const page = await browser.newPage({serviceWorkers:'block'});
  const harness = new URL('tree-matrix.html',url).href;
  await page.route(harness,route => route.fulfill({contentType:'text/html', body:'<input type="file">'}));
  await page.route('**/tree-matrix-worker.js',route => route.fulfill({
    path:fileURLToPath(new URL('./tree-matrix-worker.js',import.meta.url)), contentType:'text/javascript',
  }));
  await page.goto(harness);
  await page.setInputFiles('input',resolve(values.model));
  async function capture(mode, fixtures) {
    return page.evaluate(async args => {
      const worker = new Worker('tree-matrix-worker.js');
      let timer;
      try {
        return await new Promise((resolve,reject) => {
          timer = setTimeout(() => reject(Error('Worker timed out after 300s')),300000);
          worker.onerror = e => reject(Error(e.message));
          worker.onmessage = ({data}) => data.error ? reject(Error(data.error)) : resolve(data.result);
          worker.postMessage({...args, file:document.querySelector('input').files[0]});
        });
      } finally {
        clearTimeout(timer);
        worker.terminate();
      }
    }, {mode, visits, positions:fixtures, expectedHash:b11});
  }

  let gpu, comparedSnapshots = 0;
  const matrix = [], coverage = {B2:0, B4:0, B8:0, auto:0};
  for (const size of [9,13,19]) {
    const fixtures = positions.filter(p => p.size === size);
    let reference;
    for (const [label,mode] of Object.entries(modes)) {
      console.error(size+'x'+size+' '+label+' · '+fixtures.length+' positions × '+visits+' visits');
      const {gpu:device, limit, cases} = await capture(mode, fixtures);
      gpu ??= device;
      assert.deepEqual(device, gpu);
      assert.equal(cases.length, fixtures.length);
      if (!mode) reference = cases;
      for (const [i, entry] of cases.entries()) {
        const {name, stats, frames, elapsedMs} = entry;
        assert.equal(name,fixtures[i].name);
        assert.equal(stats.enabled,mode !== 0);
        assert.equal(stats.adaptive,mode === -1);
        assert.equal(stats.rejected,false,JSON.stringify(stats));
        assert.equal(stats.maxRows, mode === -1 ? 8 : mode || 1);
        if (mode === 0) assert.equal(stats.pairs+stats.quads+stats.octets+stats.hits,0);
        const framesSha256 = compareFrames(reference[i].frames, frames, visits, name+' '+label);
        if (mode) comparedSnapshots += visits;
        matrix.push({size, name, sgfSha256:fixtures[i].sgfSha256, rules:fixtures[i].rules,
          komi:fixtures[i].komi, mode:label, limit, framesSha256, elapsedMs, cumulativeStats:stats});
      }
      const {pairs, quads, octets, verifiedRows, verified, hits} = cases.at(-1).stats;
      const count = {B2:pairs, B4:quads, B8:octets, auto:pairs+quads+octets}[label];
      if (mode && verified && verifiedRows >= mode && count > 0) coverage[label] += hits;
    }
  }
  for (const [mode,hits] of Object.entries(coverage))
    assert.ok(hits > 0, mode+' did not actually dispatch and reuse verified rows');
  console.log(JSON.stringify({exact:true, gpu, modelSha256:b11, browser:browser.version(),
    visits, comparedSnapshots, coverage, matrix}, null, 2));
} finally {
  await browser.close();
}
