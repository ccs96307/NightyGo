// Invoked by scripts/stress_analysis.py in an isolated profile, never a user's browser.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium} from 'playwright-core';

const [url, model, sgf, seconds, hold] = process.argv.slice(2);
assert.equal(new URL(url).hostname, '127.0.0.1');
delete process.env.DISPLAY;
delete process.env.WAYLAND_DISPLAY;
const browser = await chromium.launch({
  headless:true, channel:'chrome',
  args:['--ozone-platform=headless', '--disable-gpu', '--disable-unsafe-webgpu', '--mute-audio'],
});

async function rendererRss(client) {
  const {processInfo} = await client.send('SystemInfo.getProcessInfo');
  const renderers = processInfo.filter(item => item.type === 'renderer');
  assert.ok(renderers.length > 0, 'No Chrome renderer found');
  const kib = await Promise.all(renderers.map(async ({id}) => {
    const status = await readFile('/proc/' + id + '/status', 'utf8');
    return Number(status.match(/^VmRSS:\s+(\d+) kB/m)[1]);
  }));
  return kib.reduce((sum, value) => sum + value, 0) / 1024;
}

try {
  const client = await browser.newBrowserCDPSession();
  const page = await browser.newPage({locale:'en', serviceWorkers:'block'});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(60_000);
  await page.goto(url);
  await page.setInputFiles('#file-input', sgf);
  await page.waitForFunction(() => document.querySelector('#move-count').textContent === '320');
  await page.click('#model-center');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(() => Boolean(document.querySelector('#model-select').value));
  await page.click('#save-ai-config');
  await page.click('#load-model');
  await page.waitForFunction(() => !document.querySelector('#model-dialog').open &&
    !document.querySelector('#analyze-position').disabled);
  const backend = await page.textContent('#gpu-status');
  assert.match(backend, /CPU/);
  const samples = [];
  const start = performance.now();
  while (samples.length < 2 || performance.now() - start < seconds * 1000) {
    const ply = 320 - samples.length % 2;
    if (samples.length) await page.click(ply === 319 ? '#undo' : '#redo');
    assert.equal(await page.textContent('#move-count'), String(ply));
    // Wait for a fresh, side-correct candidate set, not stale text in hidden fields.
    const row = await page.evaluate(async ({ply, hold}) => {
      const get = id => document.getElementById(id);
      const button = get('analyze-position');
      const visits = () => parseInt(get('visits').textContent.replaceAll(',', ''), 10);
      const ready = () => !get('analysis-results').hidden && visits() > 0 &&
        get('winrate-label').textContent.startsWith(ply % 2 ? 'White' : 'Black') &&
        document.querySelector('#candidate-list .candidate-winrate')?.textContent.includes('%') &&
        !get('ai-territory-toggle').disabled;
      async function until(test) {
        const deadline = performance.now() + 60_000;
        while (!test()) {
          if (performance.now() >= deadline) throw Error('Timed out: ' + get('engine-message').textContent);
          await new Promise(resolve => setTimeout(resolve, 10));
        }
      }
      const began = performance.now();
      button.click();
      await until(ready);
      const firstMs = performance.now() - began, first = visits();
      await new Promise(resolve => setTimeout(resolve, hold * 1000));
      await until(() => ready() && visits() > first);
      const last = visits(), stopping = performance.now();
      if (button.getAttribute('aria-pressed') !== 'true') throw Error('Unexpected analysis stop');
      button.click();
      await until(() => !button.disabled && button.getAttribute('aria-pressed') === 'false');
      return {first_ms:firstMs, stop_ms:performance.now()-stopping, start_visits:first, end_visits:last};
    }, {ply, hold:Number(hold)});
    const engine = page.workers().find(worker => worker.url().includes('engine-worker.js'));
    assert.ok(engine, 'Analyzer worker exited');
    const wasm = await engine.evaluate(() => moduleInstance.HEAP32.buffer.byteLength / 1048576);
    samples.push({ply, elapsed_s:(performance.now()-start)/1000, ...row,
      wasm_capacity_mib:wasm, rss_mib:await rendererRss(client)});
    assert.deepEqual(errors, []);
  }
  console.log(JSON.stringify({backend, browser:browser.version(), samples}));
} finally {
  await browser.close();
}
