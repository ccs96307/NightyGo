// Exercise a real Escape during a real IndexedDB install without fetching a network.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const [url = 'http://127.0.0.1:8000/'] = process.argv.slice(2);
const fixture = Buffer.alloc(8 * 1024 ** 2 + 1024);
fixture.set([31, 139]);
const browser = await chromium.launch({
  channel:'chrome', headless:true,
  args:['--ozone-platform=headless', '--mute-audio', '--disable-gpu', '--disable-unsafe-webgpu'],
});
try {
  for (const useLocks of [true, false]) {
    const page = await browser.newPage({serviceWorkers:'block', locale:'en'});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*.bin.gz', route => route.fulfill({body:fixture, contentType:'application/octet-stream'}));
    await page.addInitScript(locks => {
      if (!locks) Object.defineProperty(navigator, 'locks', {value:undefined});
      // Keep the publishing transaction open until the user can cancel it.
      // With locks enabled the earlier chunk has already committed.
      const add = IDBObjectStore.prototype.add;
      IDBObjectStore.prototype.add = function(...args) {
        const request = add.apply(this, args);
        if (this.name === 'modelChunks' && args[0].index === 1) {
          const hold = () => {
            window.publishing = true;
            if (!window.release) this.count().onsuccess = hold;
          };
          request.addEventListener('success', hold);
        }
        return request;
      };
    }, useLocks);
    await page.goto(url);
    assert.equal(await page.evaluate(() => Boolean(navigator.locks)), useLocks);
    await page.click('#model-center');
    await page.locator('#model-dialog[open]').waitFor();
    await page.evaluate(() => {
      window.install = document.querySelector('[data-model-url]').onclick();
    });
    await page.waitForFunction(() => window.publishing);
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.querySelector('#model-loading-dialog').open);
    await page.evaluate(async () => { window.release = true; await window.install; });

    const counts = () => page.evaluate(async () => {
      const read = request => new Promise((resolve, reject) => {
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      const db = await read(indexedDB.open('nightygo-models-v1'));
      const names = ['models', 'modelChunks', 'pendingInstalls'];
      const tx = db.transaction(names);
      const totals = await Promise.all(names.map(name => read(tx.objectStore(name).count())));
      db.close();
      return totals;
    });
    assert.deepEqual(await counts(), [0, 0, 0], 'cancel must roll back metadata, chunks and staging');
    // A cancellation after commit must not remove the completed retry.
    await page.evaluate(async () => {
      const {createModelStorage} = await import('./model-storage.js');
      const storage = createModelStorage(key => key);
      const controller = new AbortController();
      await storage.putModelChunked({id:'retry', size:128}, new Uint8Array(128),
        () => controller.abort(), controller.signal);
    });
    assert.deepEqual(await counts(), [1, 1, 0]);
    assert.deepEqual(errors, []);
    await page.close();
    console.log('PASS: cancel and retry, Web Locks =', useLocks);
  }
} finally {
  await browser.close();
}
