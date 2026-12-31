// Run against a local web server or GitHub Pages with a small real KataGo network.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const [model, url = 'http://127.0.0.1:8000/'] = process.argv.slice(2);
if (!model) throw Error('Pass the path to a KataGo .bin.gz network');
const browser = await chromium.launch({
  channel: 'chrome',
  args: ['--disable-gpu', '--disable-unsafe-webgpu'],
});
try {
  const page = await browser.newPage({
    viewport:{width:402, height:874}, hasTouch:true, locale:'en', serviceWorkers:'block',
  });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(60_000);
  await page.goto(url);
  await page.click('#settings-open');
  await page.selectOption('#board-size', '9');
  await page.selectOption('#motion', 'off');
  await page.click('#save-settings');
  await page.click('#model-center');
  await page.setInputFiles('#model-file', model);
  await page.waitForFunction(() => Boolean(document.querySelector('#model-select').value));
  await page.selectOption('#search-visits', '32');
  await page.click('#save-ai-config');
  await page.click('#load-model');
  await page.waitForFunction(() => !document.querySelector('#model-dialog').open && !document.querySelector('#analyze-position').disabled);

  const saved = () => page.evaluate(() => localStorage.getItem('ng.autosave'));
  const before = await saved();
  await page.click('#analyze-position');
  await page.waitForFunction(() => [...document.querySelectorAll('.candidate-search-visits')]
    .some(node => parseInt(node.textContent, 10) >= 12));
  await page.locator('.candidate-row[data-best][data-evaluated]').waitFor();
  await page.click('#analyze-position');
  const best = page.locator('.candidate-row[data-best]');
  assert.equal(await best.count(), 1);
  assert.equal(await best.locator('.candidate-rank').evaluate(el => getComputedStyle(el).outlineColor), 'rgb(10, 200, 250)');
  assert.match(await best.locator('.candidate-loss').textContent(), /[0-9.]+ pts lost/);
  assert.equal(await page.textContent('#winrate-label'), 'Black win rate');
  assert.match(await page.textContent('#visits'), /main search visits/);
  assert.ok(await page.locator('#go-board').evaluate(canvas => {
    const pixels = canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i] === 10 && pixels[i+1] === 200 && pixels[i+2] === 250) return true;
    }
    return false;
  }), 'The board must paint the searched best move’s cyan ring');
  const studied = page.locator('.candidate-row').filter({has:page.locator('.candidate-search-visits', {hasText:/\d+ visits/})});
  let candidate;
  for (const row of await studied.all()) {
    if (parseInt(await row.locator('.candidate-search-visits').textContent(), 10) >= 12
        && Number(await row.getAttribute('data-candidate-loc')) < 81) {
      candidate = row;
      break;
    }
  }
  assert.ok(candidate, 'Expected a searched intersection');
  const loc = Number(await candidate.getAttribute('data-candidate-loc'));
  const board = page.locator('#go-board');
  await board.scrollIntoViewIfNeeded();
  const box = await board.boundingBox();
  await page.touchscreen.tap(box.x + box.width*(.063 + (loc%9)*.874/8),
    box.y + box.height*(.063 + Math.floor(loc/9)*.874/8));
  await page.locator('#variation-controls:not([hidden])').waitFor();
  assert.equal(await page.textContent('#move-count'), '0');
  const pixels = () => board.evaluate(canvas => canvas.toDataURL());
  const first = await pixels();
  await page.click('#variation-forward');
  assert.match(await page.textContent('#variation-step'), /2 \/ /);
  assert.ok(await pixels() !== first, 'The second PV move must change the board');
  await page.click('#variation-back');
  assert.ok(await pixels() === first, 'Stepping backwards must restore that position');
  await page.click('#variation-close');
  assert.equal(await saved(), before);
  await page.locator('[data-candidate-loc="' + loc + '"]').click();
  await page.click('#analyze-position');
  await page.click('#variation-play');
  await page.waitForFunction(() => document.querySelector('#move-count').textContent === '1'
    && document.querySelector('#turn-label').textContent.includes('White')
    && document.querySelector('.candidate-winrate')?.textContent.includes('%'));
  assert.equal(await page.getAttribute('#analyze-position', 'aria-pressed'), 'true');
  assert.equal(await page.textContent('#winrate-label'), 'White win rate');
  await page.click('#analyze-position');
  await page.click('#review-game');
  await page.waitForFunction(() => !document.querySelector('#review-graph-wrap').hidden
    && document.querySelector('#cancel-review').hidden);
  const slider = page.locator('#review-slider');
  assert.equal(await slider.inputValue(), '1', 'Completed review must follow the current move');
  await slider.press('Home');
  assert.equal(await page.textContent('#move-count'), '0');
  await slider.press('End');
  assert.equal(await page.textContent('#move-count'), '1');
  const trace = await page.getAttribute('#review-trace', 'points');
  await page.click('#review-game');
  await page.waitForFunction(() => document.querySelector('#review-findings summary')
    .textContent.includes('2 cached') && document.querySelector('#cancel-review').hidden);
  assert.equal(await page.getAttribute('#review-trace', 'points'), trace,
    'A cached review must reproduce both the starting position and the played move');
  assert.deepEqual(errors, []);
  console.log('PASS candidate touch preview, replay, SGF isolation, analysis after playing and review navigation');
} finally {
  await browser.close();
}
