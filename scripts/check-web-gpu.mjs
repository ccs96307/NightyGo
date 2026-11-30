// node scripts/check-web-gpu.mjs <model.bin.gz> [Chrome executable]
// Exercise real worker WebGPU inference across varying MCTS batch sizes.
import {spawn} from 'node:child_process';
import {createReadStream} from 'node:fs';
import {mkdtemp, readFile, rm, stat} from 'node:fs/promises';
import http from 'node:http';
import {tmpdir} from 'node:os';
import path from 'node:path';

async function checkInBrowser() {
  const worker = new Worker('/engine-worker.js');
  let id = 0;
  async function request(type, args) {
    const requestId = ++id;
    return new Promise((resolve, reject) => {
      function handle({data}) {
        if (data.requestId !== requestId) return;
        if (data.type === 'error') reject(Error(data.message));
        else if (data.type === type || data.type === 'loaded') resolve(data.result);
        else return;
        worker.removeEventListener('message', handle);
      }
      worker.addEventListener('message', handle);
      worker.onerror = error => reject(Error(error.message));
      worker.postMessage({requestId, type, ...args});
    });
  }
  try {
    let adapter;
    for (let i = 0; i < 5 && !adapter; i++) {
      adapter = await navigator.gpu?.requestAdapter({powerPreference:'high-performance'}) ||
        await navigator.gpu?.requestAdapter({forceFallbackAdapter:true});
      if (!adapter) await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (!adapter) throw Error('SwiftShader adapter unavailable');
    const bytes = await (await fetch('/model.bin.gz')).arrayBuffer();
    const loaded = await request('load', {size:9, bytes});
    if (!loaded.gpu) throw Error('The WebGPU backend did not load');
    if (bytes.byteLength < 4_000_000) {
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
      const hex = Array.from(hash, byte => byte.toString(16).padStart(2,'0')).join('');
      if (hex === 'f5d32604e3675c480c7c8f6aa579a1ea857135628a0afccc8fa56330fbacd38d') {
        // This 9x9 fight takes 4,168 bytes of Asyncify save space on a real
        // neural leaf. The old 4 KiB limit aborted before completing 768 visits.
        const line = 'C4 G2 F2 E1 A8 J8 E5 A2 E3 E9 A5 C8 D3 F7 B4 D7 E7 H5 D9 H2 H8 F8 E6 H6'.split(' ');
        const moves = line.map((gtp, i) => ({
          color: 1 + i % 2,
          loc: (9 - Number(gtp.slice(1))) * 9 + 'ABCDEFGHJ'.indexOf(gtp[0]),
        }));
        const deep = await request('analyzeCandidates', {moves, toPlay:1, komi:6.5, rules:'Chinese',
          visits:768, maxSearchTimeMs:240000});
        if (deep.rootVisits !== 768) throw Error('Interrupted during a deep GPU playout at ' + deep.rootVisits + ' visits');
      }
    }
    const start = {moves:[], toPlay:1, komi:6.5};
    const first = await request('analyze', start);
    const options = {...start, visits:8, maxSearchTimeMs:60000};
    const snapshot = await request('analyzeCandidates', options);
    const resumed = await request('analyzeCandidates', options);
    if (snapshot.rootVisits !== 8 || resumed.rootVisits !== 16) throw Error('Incorrect root search budget');
    const best = resumed.candidates[0];
    if (!best || !best.visits || best.pv[0] !== best.loc) throw Error('Missing searched continuation');
    const child = {moves:[{color:1, loc:best.loc}], toPlay:2, komi:6.5};
    await request('analyze', child);
    const search = await request('search', {...child, visits:2, maxSearchTimeMs:60000});
    if (search.rootVisits < best.visits + 2) throw Error('Played subtree lost its visits');
    const repeat = await request('analyze', start);
    for (const key of ['value','ownership']) {
      const delta = Math.max(...first[key].map((v,i) => Math.abs(v - repeat[key][i])));
      if (!(delta <= 1e-5)) throw Error('Repeating the same position changed '+key+' by '+delta);
    }
    await request('blankReadback', {});
    let failure;
    try { await request('analyze', start); } catch (error) { failure = error.message; }
    if (!failure?.includes('empty neural-network output')) throw Error('Blank GPU readback produced a result');
    await fetch('/result', {method:'POST', body:'PASS real WebGPU: stable search weights and explicit rejection of blank readbacks'});
  } catch (error) {
    await fetch('/result', {method:'POST', body:String(error)});
  } finally {
    worker.terminate();
  }
}

if (!process.argv[2]) throw Error('Supply a .bin.gz test model');
await stat(process.argv[2]);
const files = new Map([['/model.bin.gz', process.argv[2]], ...[
  '/engine-worker.js','/assets/engine/kataeval.js','/assets/engine/kataeval.wasm',
].map(name => [name,new URL('../web'+name,import.meta.url)])]);
let finish;
const result = new Promise((resolve,reject) => { finish = {resolve,reject}; });
const server = http.createServer(async (req,res) => {
  if (req.url === '/result' && req.method === 'POST') {
    let report = '';
    for await (const chunk of req) report += chunk.toString();
    res.end();
    if (report.startsWith('PASS ')) finish.resolve(report); else finish.reject(Error(report));
  } else if (req.url === '/') {
    res.setHeader('Content-Type', 'text/html');
    res.end('<script>('+checkInBrowser.toString()+')()</script>');
  } else if (req.url === '/engine-worker.js') {
    // Inject an unwritten readback into the test worker after the real GPU checks.
    res.setHeader('Content-Type', 'text/javascript');
    res.end(await readFile(files.get(req.url), 'utf8') + `
      const dispatch = self.onmessage;
      self.onmessage = event => {
        if (event.data.type !== 'blankReadback') return dispatch(event);
        const original = GPUBuffer.prototype.getMappedRange;
        GPUBuffer.prototype.getMappedRange = function(...args) {
          return new ArrayBuffer(original.apply(this,args).byteLength);
        };
        self.postMessage({type:'blankReadback', requestId:event.data.requestId});
      };
    `);
  } else if (files.has(req.url)) {
    res.setHeader('Content-Type', req.url.endsWith('.js') ? 'text/javascript' :
      req.url.endsWith('.wasm') ? 'application/wasm' : 'application/octet-stream');
    createReadStream(files.get(req.url)).on('error', err => {res.destroy(); finish.reject(err)}).pipe(res);
  } else {
    res.writeHead(404).end();
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const profile = await mkdtemp(path.join(tmpdir(),'nightygo-webgpu-'));
const browser = spawn(process.argv[3] || 'google-chrome', [
  '--headless=new','--disable-background-networking','--no-first-run','--enable-unsafe-webgpu',
  '--enable-unsafe-swiftshader','--remote-debugging-port=0','--enable-features=Vulkan','--use-vulkan=swiftshader','--use-angle=swiftshader',
  '--user-data-dir='+profile,'http://127.0.0.1:'+server.address().port,
], {stdio:['ignore','ignore','inherit']});
const exited = new Promise(resolve => browser.on('close', resolve));
browser.on('error', finish.reject);
browser.on('exit', code => finish.reject(Error('Chrome exited with '+code)));
const timeout = setTimeout(() => finish.reject(Error('WebGPU inference timed out')), 270000);
try {
  console.log(await result);
} finally {
  clearTimeout(timeout);
  browser.kill();
  await exited;
  server.close();
  await rm(profile, {recursive:true, force:true, maxRetries:3});
}
