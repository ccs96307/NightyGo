// The default test injects the worker notification into a real CPU session.
// --webgpu instead destroys the local test worker's actual GPUDevice.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const [model, url = 'http://127.0.0.1:8000/', mode] = process.argv.slice(2);
if (!model) throw Error('Pass a small local KataGo .bin.gz network');
assert.equal(new URL(url).hostname, '127.0.0.1');
delete process.env.DISPLAY;
delete process.env.WAYLAND_DISPLAY;
const gpu = mode === '--webgpu';
const browser = await chromium.launch({
  headless:true, chromiumSandbox:true, channel:'chrome',
  args:['--ozone-platform=headless', '--mute-audio', ...(gpu
    ? ['--enable-unsafe-webgpu', '--ignore-gpu-blocklist', '--enable-features=Vulkan',
      '--use-angle=vulkan', '--disable-vulkan-surface']
    : ['--disable-gpu', '--disable-unsafe-webgpu'])],
});

try {
  const page = await browser.newPage({locale:'en', serviceWorkers:'block'});
  page.setDefaultTimeout(45_000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (gpu) {
    await page.route('**/engine-worker.js*', async route => {
      const response = await route.fetch();
      const observe = 'const original = GPUAdapter.prototype.requestDevice;\n' +
        'GPUAdapter.prototype.requestDevice = async function(...args) {\n' +
        '  return self.testDevice = await original.apply(this, args);\n};\n';
      await route.fulfill({response, body:observe + await response.text()});
    });
  }
  await page.addInitScript(() => {
    window.engines = [];
    window.Worker = class extends Worker {
      constructor(...args) {
        super(...args);
        if (!String(args[0]).includes('engine-worker.js')) return;
        window.engines.push(this);
        this.addEventListener('message', event => {
          if (window.hold && event.data.type === 'loaded') {
            event.stopImmediatePropagation();
            window.hold = false;
            window.releaseLoad = () => this.dispatchEvent(new MessageEvent('message', {data:event.data}));
          }
        });
      }
    };
    window.notifyLost = (n = -1) => window.engines.at(n).dispatchEvent(
      new MessageEvent('message', {data:{type:'deviceLost'}}));
  });
  const lose = async () => {
    if (!gpu) return page.evaluate(() => window.notifyLost());
    assert.match(await page.textContent('#gpu-status'), /WebGPU/);
    const engine = page.workers().filter(w => w.url().includes('engine-worker.js')).at(-1);
    assert.ok(engine);
    await engine.evaluate(() => {
      if (!self.testDevice) throw Error('Did not capture a GPUDevice');
      // Return before the application retires this worker.
      setTimeout(() => self.testDevice.destroy(), 0);
    });
  };
  const ready = () => page.waitForFunction(() =>
    !document.querySelector('#model-dialog').open && !document.querySelector('#analyze-position').disabled
    && /Analyze position/i.test(document.querySelector('#analyze-position').textContent));
  const stopped = () => page.waitForFunction(() =>
    document.querySelector('#analyze-position').disabled &&
    document.querySelector('#engine-message').textContent.includes('recovery failed'));
  const count = () => page.evaluate(() => window.engines.length);
  await page.goto(url);
  await page.click('#settings-open');
  await page.selectOption('#board-size','9');
  await page.selectOption('#motion','off');
  await page.click('#save-settings');
  await page.click('#model-center');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(() => Boolean(document.querySelector('#model-select').value));
  const id = await page.inputValue('#model-select');
  await page.selectOption('#search-visits','32');
  await page.click('#save-ai-config');
  await page.click('#load-model');
  await ready();
  await page.click('#analyze-position');
  await page.waitForSelector('.candidate-row[data-best][data-evaluated]');
  await lose();
  await page.waitForFunction(() => window.engines.length === 2);
  await page.waitForSelector('.candidate-row[data-best][data-evaluated]');
  assert.equal(await page.getAttribute('#analyze-position', 'aria-pressed'), 'true');
  assert.equal(await page.evaluate(() => localStorage.getItem('ng.last-model-id')), id);
  await page.evaluate(() => window.notifyLost(0)); // obsolete worker
  assert.equal(await count(), 2);
  await lose();
  await stopped();
  assert.equal(await count(), 2, 'the retry worker must not trigger another retry');
  assert.ok(await page.isHidden('#analysis-results'));
  for (const language of ['zh-Hant','zh-Hans','ja','ko','en']) {
    await page.selectOption('#language', language);
    const status = await page.textContent('#engine-message');
    assert.match(status, /WebGPU/);
    if (language !== 'en') assert.doesNotMatch(status, /recovery failed/);
  }
  console.log('PASS: automatic recovery, resumed live recommendations, second loss stops, five languages',
    gpu ? '(GPUDevice.destroy)' : '(CPU with injected loss events)');

  if (!gpu) {
    // Manual activation starts a new lineage. Suspend delivery of the loaded
    // message until after the user cancels, then replay the obsolete message.
    for (const action of ['cancel','replace']) {
      await page.click('#model-center');
      await page.click('#load-model');
      await ready();
      await page.evaluate(() => {
        window.releaseLoad = null;
        window.hold = true;
        window.notifyLost();
      });
      await page.waitForFunction(() => !!window.releaseLoad);
      if (action === 'cancel') {
        await page.click('#analyze-position');
        assert.match(await page.textContent('#engine-message'), /cancelled/);
      } else {
        await page.click('#model-center');
        await page.setInputFiles('#model-file', model);
        await page.waitForFunction(id => document.querySelector('#model-select').value !== id, id);
        const next = await page.inputValue('#model-select');
        await page.click('#load-model');
        await ready();
        assert.equal(await page.evaluate(() => localStorage.getItem('ng.last-model-id')), next);
      }
      await page.evaluate(() => window.releaseLoad());
      assert.equal(await page.isDisabled('#analyze-position'), action === 'cancel');
      assert.equal(await page.getAttribute('#analyze-position','aria-pressed'), 'false');
    }
    console.log('PASS: recovery cancellation, model switch, late load rejection');
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
