// Run against a local web server or Pages. No model or network access is needed.
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

const url = process.argv[2] || 'http://127.0.0.1:8000/';
const browser = await chromium.launch({channel:'chrome'});

// Sample the composited background behind the text. Merely reading CSS
// backgroundColor would miss gradients, alpha blending and translucent panels.
async function checkInk(page, selector, hover = false) {
  const el = page.locator(selector).first();
  await el.scrollIntoViewIfNeeded();
  if (hover) await el.hover();
  else await page.mouse.move(0,0);
  const ink = await el.evaluate(node => {
    const css = getComputedStyle(node);
    const color = node.tagName === 'text' ? css.fill : css.color;
    node.setAttribute('data-contrast-probe','');
    return color.match(/[\d.]+/g).slice(0,3).map(Number);
  });
  const png = await el.screenshot({animations:'disabled'});
  await el.evaluate(node => node.removeAttribute('data-contrast-probe'));
  const ratio = await page.evaluate(async ({image,ink}) => {
    const png = await fetch('data:image/png;base64,'+image).then(r => r.blob());
    const bitmap = await createImageBitmap(png);
    const ctx = new OffscreenCanvas(bitmap.width,bitmap.height).getContext('2d');
    ctx.drawImage(bitmap,0,0);
    function luminance(rgb) {
      const [r,g,b] = rgb.map(x => x/255).map(x => x<=.04045 ? x/12.92 : ((x+.055)/1.055)**2.4);
      return .2126*r+.7152*g+.0722*b;
    }
    const fg = luminance(ink);
    return Math.min(...[.2,.4,.6,.8].map(x => {
      const bg = luminance([...ctx.getImageData(Math.floor(bitmap.width*x),Math.floor(bitmap.height*.5),1,1).data]);
      return (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05);
    }));
  },{image:png.toString('base64'),ink});
  assert.ok(ratio >= 4.5, selector+' contrast '+ratio.toFixed(2)+':1');
  return ratio;
}

try {
  for (const width of [1250,402]) {
    const page = await browser.newPage({viewport:{width,height:874}, locale:'en', serviceWorkers:'block', reducedMotion:'reduce'});
    await page.goto(url);
    await page.setInputFiles('#file-input',{name:'contrast.sgf',mimeType:'application/x-go-sgf',
      buffer:Buffer.from('(;SZ[9]GN[Contrast];B[bb];W[cc]SQ[bb]TR[cc]LB[dd:A])')});
    await page.waitForFunction(() => document.querySelector('#game-name').textContent === 'Contrast');
    // Hide all foreground ink, including switch dots, before sampling the
    // background. Visibility preserves the label's original layout.
    await page.addStyleTag({content:'[data-contrast-probe],[data-contrast-probe] *{-webkit-text-fill-color:transparent!important;text-shadow:none!important}[data-contrast-probe] .action-icon,.estimate-bar [data-contrast-probe]::before{visibility:hidden}svg [data-contrast-probe]{fill:transparent!important} html{scroll-behavior:auto!important} *{transition:none!important}'});
    for (const theme of ['dark','light','mimi']) {
      await page.click('#settings-open');
      await page.selectOption('#theme',theme);
      await page.selectOption('#motion','off');
      await page.click('#save-settings');
      const browserColors = () => page.evaluate(() => ({
        theme:document.documentElement.dataset.theme, scheme:getComputedStyle(document.documentElement).colorScheme,
        bar:document.querySelector('meta[name="theme-color"]').content,
        surface:getComputedStyle(document.body).getPropertyValue('--bg').trim(),
      }));
      const original = await browserColors();
      assert.equal(original.theme,theme); assert.equal(original.bar,original.surface);
      assert.equal(original.scheme,theme === 'dark' ? 'dark' : 'light');
      const graphicalContrast = await page.evaluate(() => {
        const pixels = document.createElement('canvas').getContext('2d');
        const lum = value => {
          pixels.fillStyle = value; pixels.fillRect(0,0,1,1);
          const [r,g,b] = [...pixels.getImageData(0,0,1,1).data].map(c => c/255)
            .map(c => c<=.04045 ? c/12.92 : ((c+.055)/1.055)**2.4);
          return .2126*r+.7152*g+.0722*b;
        };
        const contrast = (a,b) => (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
        const root = getComputedStyle(document.documentElement);
        const scrollColors = root.scrollbarColor.match(/rgba?\([^)]+\)/g);
        const spinner = getComputedStyle(document.querySelector('.loading-spinner'));
        return [contrast(...scrollColors.map(lum)),contrast(lum(spinner.borderTopColor),lum(spinner.borderBottomColor))];
      });
      assert.ok(graphicalContrast.every(v => v>=3),'scrollbar or spinner below 3:1');

      await page.click('#settings-open');
      await page.selectOption('#theme',theme === 'dark' ? 'light' : 'dark');
      const preview = await browserColors();
      assert.equal(preview.bar,preview.surface); assert.notEqual(preview.bar,original.bar);
      await page.click('#settings-dialog button[value="cancel"]');
      await page.waitForFunction(theme => !document.querySelector('#settings-dialog').open && document.documentElement.dataset.theme === theme,theme);
      assert.deepEqual(await browserColors(),original);
      await page.evaluate(() => {
        document.querySelector('#ai-progress').hidden=false;
        document.querySelector('#ai-progress-message').textContent='Analyzing';
        document.querySelector('#ai-model-status').className='is-ready';
        document.querySelector('#ai-model-status').textContent='Ready';
        document.querySelector('#score-game').setAttribute('aria-pressed','true');
      });
      const samples = [];
      for (const selector of ['.eyebrow','.record-tools .button-primary','#ai-model-status','#ai-progress-message',
        '#tree-count','.tree-node:not(.current) text','#score-game','#move-position']) {
        samples.push(await checkInk(page,selector));
      }
      samples.push(await checkInk(page,'#edit-info',true));
      await page.click('#model-center');
      await page.waitForFunction(() => document.querySelector('#model-dialog').open);
      for (const selector of ['.model-step','.storage-note','.model-license a','.model-choice-featured b','.model-choice-featured small']) {
        samples.push(await checkInk(page,selector));
      }
      assert.ok(await page.locator('.model-dialog-scroll').evaluate(el => el.scrollWidth<=el.clientWidth+1));
      await page.evaluate(() => {
        document.querySelector('#model-dialog').close();
        const dialog=document.querySelector('#model-loading-dialog');
        dialog.showModal();
        dialog.querySelector('.loading-status').textContent='Storing model';
        dialog.querySelector('.model-progress-detail').textContent='123 MB';
        [...dialog.querySelectorAll('li')].forEach((el,i) => {el.dataset.state=['complete','active','pending','pending'][i];});
      });
      for (const selector of ['.loading-status','.model-progress-detail','li[data-state="pending"] .step-indicator',
        'li[data-state="complete"] span:last-child']) samples.push(await checkInk(page,selector));
      await page.locator('#model-loading-dialog').evaluate(el => el.close());
      console.log(theme,width,samples.length+' text states, minimum '+Math.min(...samples).toFixed(2)+':1');
    }
    await page.close();
  }
} finally {
  await browser.close();
}
