// Run against a static server serving web/. Intentionally never open a GUI or connect to an AI model.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const url = process.argv[2] || 'http://127.0.0.1:8000/';
const browser = await chromium.launch({
  channel: 'chrome', headless: true, chromiumSandbox: true,
  args: ['--ozone-platform=headless', '--mute-audio', '--disable-gpu'],
});
try {
  const page = await browser.newPage({serviceWorkers:'block', locale:'en', reducedMotion:'reduce'});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(5000);
  await page.goto(url);
  await page.setInputFiles('#file-input', {name:'Game.sgf', mimeType:'application/x-go-sgf',
    buffer:Buffer.from('(;SZ[9]GN[Navigation];B[cc];W[ee])')});
  await page.waitForFunction(() => document.querySelector('#game-name').textContent === 'Navigation');
  await page.addStyleTag({content:'html{scroll-behavior:auto!important} *{transition:none!important}'});
  for (const id of ['first','previous','next','last','variation-back','variation-forward']) {
    const el = page.locator('#'+id);
    assert.equal(await el.textContent(), '');
    assert.ok(await el.getAttribute('aria-label'));
    assert.equal(await el.locator('svg path').count(), 1);
  }
  for (const width of [1280,402,320]) {
    await page.setViewportSize({width, height:874});
    for (const [name,count] of [['first',0],['next',1],['last',2],['previous',1],['next',2]]) {
      const button = page.locator('#'+name);
      const rect = await button.boundingBox();
      assert.ok(rect.width >= 44 && rect.height >= 44 && rect.x >= 0 && rect.x+rect.width <= width);
      await button.click();
      assert.equal(await page.locator('#move-count').textContent(), String(count));
    }
  }
  assert.equal(await page.locator('.hero-row').count(), 0);
  const actions = page.locator('.record-tools button');
  assert.deepEqual(await actions.evaluateAll(buttons => buttons.map(button => button.id)),
    ['new-game','import-button','save-sgf','send-mail']);
  for (const language of ['zh-Hant','zh-Hans','ja','ko','en']) {
    await page.selectOption('#language',language);
    assert.ok(await actions.evaluateAll(buttons => buttons.every(button =>
      button.getBoundingClientRect().right <= innerWidth && button.scrollWidth <= button.clientWidth
      && button.clientHeight >= 44 && !!button.textContent.trim())));
  }
  await page.click('#send-mail');
  assert.ok(await page.locator('#mail-dialog').isVisible());
  await page.click('#mail-dialog .close-modal');
  const download = page.waitForEvent('download');
  await page.click('#save-sgf');
  assert.match((await download).suggestedFilename(), /\.sgf$/);
  const records = () => page.evaluate(() => JSON.parse(localStorage.getItem('ng.library')));
  const backup = () => page.evaluate(() => localStorage.getItem('ng.autosave'));
  const original = await records();
  assert.equal(original.length,1);
  // Legacy records may share a title or timestamp. Only the selected SGF should disappear.
  await page.evaluate(() => {
    const [record] = JSON.parse(localStorage.getItem('ng.library'));
    localStorage.setItem('ng.library',JSON.stringify([record,{...record,id:123,event:'Keep',
      sgf:'(;SZ[9]GN[Other];B[bb])',tags:['separate']}]));
  });
  await page.reload();
  await page.waitForFunction(() => document.querySelector('#game-name').textContent === 'Navigation');
  const autosave = await backup();
  await page.click('#local-records summary');
  await page.locator('.library-tags').first().fill('opening, game');
  await page.locator('.library-tags').first().blur();
  assert.deepEqual((await records())[0].tags,['opening','game']);
  await page.fill('#library-search','opening');
  assert.equal(await page.locator('.library-card').count(),1);
  for (const language of ['zh-Hant','zh-Hans','ja','ko','en']) {
    await page.selectOption('#language',language);
    await page.click('.library-delete');
    const msg = await page.locator('.library-confirm p').innerText();
    assert.ok(msg.length > 10 && !msg.includes('confirmRecord'));
    await page.click('.library-confirm .cancel');
    assert.equal((await records()).length,2);
  }
  await page.click('.library-delete');
  await page.click('.library-confirm .confirm');
  assert.deepEqual((await records()).map(g => g.id),[123]);
  assert.equal(await backup(),autosave);
  assert.equal(await page.locator('#game-name').textContent(),'Navigation');
  await page.reload();
  await page.click('#local-records summary');
  await page.click('.library-open');
  assert.equal(await page.locator('#game-name').textContent(),'Other');
  await page.click('.library-delete');
  await page.click('.library-confirm .confirm');
  assert.deepEqual(await records(),[]);
  assert.equal(await page.locator('#local-records').isVisible(),false);
  assert.deepEqual(errors, []);
  console.log('PASS: SVG navigation and file actions');
} finally {
  await browser.close();
}
