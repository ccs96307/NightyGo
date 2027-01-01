// Local Chromium CPU integration: pass a small real KataGo .bin.gz and a test URL.
import assert from 'node:assert/strict';
import {statSync} from 'node:fs';
import {chromium} from 'playwright-core';

const [model, url = 'http://127.0.0.1:8000/'] = process.argv.slice(2);
if (!model) throw Error('Pass a small KataGo .bin.gz network');
const browser = await chromium.launch({
  channel:'chrome', headless:true,
  args:['--ozone-platform=headless', '--mute-audio', '--disable-gpu', '--disable-unsafe-webgpu'],
});
try {
  const page = await browser.newPage({serviceWorkers:'block', locale:'en'});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(60_000);
  await page.addInitScript(() => {
    const stats = window.modelStats = {workers:0, reads:0, loads:0, copied:0};
    const get = IDBObjectStore.prototype.get;
    IDBObjectStore.prototype.get = function(...args) {
      if (this.name === 'models') stats.reads++;
      return get.apply(this, args);
    };
    window.Worker = class extends Worker {
      constructor(...args) {
        super(...args);
        if (String(args[0]).includes('engine-worker.js')) {
          stats.workers++;
          if (sessionStorage.getItem('hold') && stats.workers === 1) {
            this.addEventListener('message', event => {
              if (event.data.type !== 'loaded' || window.releaseLoad) return;
              event.stopImmediatePropagation();
              window.releaseLoad = () => this.dispatchEvent(new MessageEvent('message', {data:event.data}));
            });
          }
        }
      }
      postMessage(data, ...args) {
        super.postMessage(data, ...args);
        if (data.type === 'load') {
          stats.loads++;
          if (data.bytes.byteLength) stats.copied++;
        }
      }
    };
  });
  const metrics = () => page.evaluate(() => ({...modelStats, id:localStorage.getItem('ng.last-model-id')}));
  const ready = () => page.waitForFunction(() => !document.querySelector('#model-dialog').open
    && !document.querySelector('#model-loading-dialog').open
    && !document.querySelector('#analyze-position').disabled);
  async function activate() {
    const start = await page.evaluate(() => {
      const start = performance.now();
      document.querySelector('#load-model').click();
      return start;
    });
    await ready();
    return Math.round(await page.evaluate(start => performance.now() - start, start));
  }

  await page.goto(url);
  await page.click('#settings-open');
  await page.selectOption('#board-size', '9');
  await page.selectOption('#motion', 'off');
  await page.click('#save-settings');
  await page.click('#model-center');
  await page.waitForSelector('#model-dialog[open]');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(() => Boolean(document.querySelector('#model-select').value));
  const id = await page.inputValue('#model-select');
  await page.selectOption('#search-visits', '32');
  await page.click('#save-ai-config');
  const coldMs = await activate(), cold = await metrics();
  await page.click('#model-center');
  await page.waitForSelector('#model-dialog[open]');
  const warmMs = await activate(), warm = await metrics();
  await page.reload();
  await ready();
  const restored = await metrics();
  console.log(JSON.stringify({coldMs, warmMs, cold, warm, restored}));
  assert.equal(cold.id, id);
  assert.equal(cold.copied, 0);
  if (statSync(model).size <= 16 * 1024 ** 2) assert.equal(cold.reads, 0);
  assert.deepEqual(warm, cold, 'reselecting a network must reuse its worker without any reads');
  assert.deepEqual(restored, {workers:1, reads:1, loads:1, copied:0, id});

  // This exercises the real WASM backend after deleting the temporary MEMFS file.
  await page.click('#analyze-position');
  await page.locator('.candidate-row[data-best][data-evaluated]').waitFor();
  await page.click('#analyze-position');
  await page.click('#model-center');
  await page.waitForSelector('#model-dialog[open]');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(id => document.querySelector('#model-select').value !== id, id);
  const second = await page.inputValue('#model-select');
  assert.ok(second);
  assert.equal((await metrics()).id, id, 'import alone is not activation');
  await activate();
  assert.deepEqual(await metrics(), {...restored, id:second, workers:2, loads:2,
    reads:restored.reads + cold.reads});
  // A manual selection during automatic restore joins the same load. A
  // different selection supersedes it, even on late worker delivery.
  await page.evaluate(() => sessionStorage.setItem('hold', '1'));
  await page.reload();
  await page.waitForFunction(() => Boolean(window.releaseLoad));
  await page.click('#model-center');
  await page.waitForSelector('#model-dialog[open]');
  await page.click('#load-model');
  assert.equal((await metrics()).workers, 1);
  await page.selectOption('#model-select', id);
  await activate();
  await page.evaluate(() => window.releaseLoad());
  assert.deepEqual(await metrics(), {...restored, workers:2, reads:2, loads:2});
  // Intercept the catalog link with the same fixture: no network dependency.
  await page.route('**/*.bin.gz', route => route.fulfill({path:model, contentType:'application/octet-stream'}));
  await page.click('#model-center');
  await page.waitForSelector('#model-dialog[open]');
  await page.locator('[data-model-url]').first().click();
  await ready();
  const installed = await metrics();
  assert.notEqual(installed.id, id);
  assert.deepEqual(installed, {...restored, id:installed.id, workers:3, reads:2, loads:3});
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
