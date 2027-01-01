// Use a real CPU KataGo worker in an isolated profile. No visible window or GPU.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const [model, url = 'http://127.0.0.1:8000/'] = process.argv.slice(2);
if (!model) throw Error('Pass the path to a KataGo .bin.gz network');
assert.equal(new URL(url).hostname, '127.0.0.1');
delete process.env.DISPLAY;
delete process.env.WAYLAND_DISPLAY;
const browser = await chromium.launch({
  headless:true, chromiumSandbox:true, channel:'chrome',
  args:['--ozone-platform=headless', '--disable-gpu', '--disable-unsafe-webgpu', '--mute-audio'],
});
try {
  const page = await browser.newPage({viewport:{width:402,height:874}, locale:'en', serviceWorkers:'block'});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(15_000);
  await page.goto(url);
  await page.click('#settings-open');
  await page.selectOption('#board-size', '9');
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
  assert.match(await page.textContent('#gpu-status'), /CPU/);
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
  await page.click(ai);
  assert.equal(await pressed(ai), 'true');
  await page.click(stop);
  assert.equal(await pressed(ai), 'false');
  assert.ok(await page.isHidden('#board-estimate'));
  assert.deepEqual(errors, []);
  console.log('PASS independent standalone AI map, mutually exclusive rule and AI displays, analysis stop');
} finally {
  await browser.close();
}
