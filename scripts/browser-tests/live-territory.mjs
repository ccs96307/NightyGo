// Headless CPU 9x9 or hardware 19x19 (--webgpu), with a real local network.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const [model, url = 'http://127.0.0.1:8000/'] = process.argv.slice(2);
if (!model) throw Error('Pass the path to a KataGo .bin.gz network');
assert.equal(new URL(url).hostname, '127.0.0.1');
delete process.env.DISPLAY;
delete process.env.WAYLAND_DISPLAY;
const gpu = process.argv.includes('--webgpu');
const size = gpu ? 19 : 9;
const browser = await chromium.launch({
  headless:true, chromiumSandbox:true, channel:'chrome',
  args:['--ozone-platform=headless','--mute-audio', ...(gpu
    ? ['--enable-unsafe-webgpu','--ignore-gpu-blocklist','--enable-features=Vulkan','--use-angle=vulkan','--disable-vulkan-surface']
    : ['--disable-gpu','--disable-unsafe-webgpu'])],
});
try {
  const page = await browser.newPage({viewport:{width:402,height:874}, locale:'en', serviceWorkers:'block'});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(gpu ? 60_000 : 20_000);
  // Withhold the obsolete stream's *final* response, not the search data.
  // A navigation must never depend on that acknowledgement.
  await page.addInitScript(() => {
    window.Worker = class extends Worker {
      constructor(...args) {
        super(...args);
        this.addEventListener('message', event => {
          if (window.blockOldAck && event.data.type === 'analyzeCandidates' && event.data.result?.stopped) {
            window.droppedAck = true;
            event.stopImmediatePropagation();
          }
        });
      }
    };
  });
  await page.goto(url);
  await page.click('#settings-open');
  await page.selectOption('#board-size', String(size));
  await page.selectOption('#motion', 'off');
  await page.click('#save-settings');
  const ai = '#ai-territory-toggle', rule = '#score-game', stop = '#analyze-position';
  const pressed = selector => page.getAttribute(selector, 'aria-pressed');
  assert.ok(await page.isDisabled(ai));
  for (const language of ['zh-Hant','zh-Hans','ko','ja','en']) {
    await page.selectOption('#language', language);
    assert.notEqual(await page.textContent('#estimate-title'), 'estimateTitle');
    assert.ok(await page.locator('.estimate-bar').evaluate(el => el.scrollWidth <= el.clientWidth));
  }
  await page.click('#model-center');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(() => Boolean(document.querySelector('#model-select').value));
  await page.selectOption('#search-visits', '32');
  await page.click('#save-ai-config');
  await page.click('#load-model');
  await page.waitForFunction(() => !document.querySelector('#model-dialog').open &&
    !document.querySelector('#analyze-position').disabled);
  assert.match(await page.textContent('#gpu-status'), gpu ? /WebGPU/ : /CPU/);
  await page.click(ai);
  await page.waitForSelector('#ai-territory-toggle[aria-busy=false]');
  assert.equal(await pressed(ai), 'true');
  assert.equal(await pressed(stop), 'false');
  assert.ok(await page.isVisible('#board-estimate'));
  assert.ok(await page.isHidden('#analysis-results'));
  await page.click(rule);
  await page.click('#dead-stones-toggle');
  assert.equal(await pressed(rule), 'true');
  assert.equal(await pressed(ai), 'false');
  await page.click(ai);
  assert.equal(await pressed(rule), 'false');
  assert.equal(await pressed('#dead-stones-toggle'), 'false');
  await page.click(ai);
  assert.ok(await page.isHidden('#board-estimate'));
  await page.click(stop);
  await page.waitForSelector('.candidate-row[data-best][data-evaluated]');
  assert.equal(await pressed(ai), 'false');
  assert.ok(await page.isHidden('#board-estimate'));
  await page.evaluate(() => {
    const launch = document.querySelector('#model-center');
    launch.click();
    launch.click();
  });
  await page.waitForSelector('#model-dialog[open]');
  await page.keyboard.press('Escape');
  await page.waitForSelector('#analyze-position[aria-pressed=true]');
  await page.waitForSelector('#analysis-results:not([data-preview]) .candidate-row[data-best]');
  for (const source of [rule, ai]) {
    await page.locator('.candidate-row[data-best]').click();
    assert.ok(await page.isVisible('#variation-controls'));
    await page.click(source);
    assert.ok(await page.isHidden('#variation-controls'));
    assert.ok(await page.isVisible('#board-estimate'));
    assert.equal(await page.textContent('#move-count'), '0');
    assert.equal(await pressed(source), 'true');
    assert.equal(await pressed(stop), 'true');
  }
  await page.click(stop);
  assert.equal(await pressed(ai), 'false');
  assert.ok(await page.isHidden('#board-estimate'));
  await page.waitForSelector('#analyze-position:enabled');
  await page.click(stop);
  await page.evaluate(() => { window.blockOldAck = true; });
  const fresh = side => page.waitForFunction(side =>
    !document.querySelector('#analysis-results').hasAttribute('data-preview')
    && document.querySelector('#winrate-label').textContent.startsWith(side)
    && document.querySelector('.candidate-row[data-best][data-evaluated]'), side);
  await fresh('Black');
  const play = () => page.evaluate(size => {
    window.playTime = performance.now();
    const canvas = document.querySelector('#go-board');
    const {left, top, width} = canvas.getBoundingClientRect();
    const location = Array.from({length:size*size}, (_, i) => i).find(i =>
      !window.played?.includes(i) && !document.querySelector('[data-candidate-loc="' + i + '"]'));
    (window.played ??= []).push(location);
    const point = i => width * (.063 + .874 * i / (size-1));
    canvas.dispatchEvent(new PointerEvent('pointerdown', {pointerType:'mouse', isPrimary:true,
      clientX:left + point(location % size), clientY:top + point(Math.floor(location / size))}));
    return [document.querySelector('#move-count').textContent, document.querySelector('#analysis-results').hidden,
      document.querySelector('#candidate-list').childElementCount, document.querySelector('#board-estimate').hidden];
  }, size);
  // A promoted subtree can be ready before the first new timed dispatch.
  await page.waitForSelector('#analysis-performance:visible');
  await page.click('#analysis-performance summary');
  await page.waitForFunction(() => /ms/.test(document.querySelector('[data-metric=inferenceMs]').textContent));
  const elapsed = () => page.evaluate(() => Math.round(performance.now() - window.playTime));
  assert.deepEqual(await play(), ['1', true, 0, true]);
  await fresh('White');
  const first = await elapsed();
  assert.deepEqual(await play(), ['2', true, 0, true]);
  await fresh('Black');
  console.log('First fresh candidate UI observed after consecutive moves (ms)',first,await elapsed());
  assert.ok(await page.evaluate(() => window.droppedAck));
  const preview = await page.evaluate(async () => {
    for (const id of ['undo', 'redo', 'undo', 'redo', 'undo']) document.getElementById(id).click();
    window.blockOldAck = false;
    // Observe the UI before the browser can deliver a new worker message.
    await Promise.resolve();
    await Promise.resolve();
    return [document.querySelector('#analysis-results').hasAttribute('data-preview'),
      document.querySelector('#winrate-label').textContent, document.querySelector('#visits').textContent];
  });
  assert.deepEqual(preview.slice(0,2), [true, 'White win rate']);
  assert.match(preview[2], /Previous search/);
  await fresh('White');
  assert.equal(await page.textContent('#move-count'), '1');
  assert.equal(await pressed(stop), 'true');
  await page.click(stop);
  await page.waitForSelector('#analyze-position:enabled');
  assert.ok(await page.isHidden('#analysis-performance'));
  assert.deepEqual(errors, []);
  console.log('PASS consecutive placements and rapid navigation with missing old stop acknowledgements');
  console.log('PASS independent standalone AI map, mutually exclusive rule and AI displays, analysis stop');
} finally {
  await browser.close();
}
