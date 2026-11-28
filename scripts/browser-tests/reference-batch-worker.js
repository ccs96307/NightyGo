// Served by the Playwright reference test on the app's origin. Use the same
// loaded WASM instance and device as single-position inference.
importScripts('engine-worker.js');
const productionHandler = self.onmessage;
self.onmessage = async event => {
  const {type, requestId, moves} = event.data;
  if (type !== 'referenceBatch') return productionHandler(event);
  const m = moduleInstance;
  const count = 16, area = 19 * 19;
  const stones = m._malloc(count * area * 4), players = m._malloc(count * 4);
  const policies = m._malloc(count * (area + 1) * 4), values = m._malloc(count * 5 * 4);
  try {
    const board = new Int32Array(area);
    for (const {loc, color} of moves) board[loc] = color;
    async function evaluate(n) {
      const args = [stones, players, n, 6.5, policies, values];
      const ok = await m.ccall('kgeEvalBatch', 'number', args.map(() => 'number'), args, {async:true});
      if (!ok) throw Error(m.ccall('kgeError','string',[],[]));
      return Array.from({length:n}, (_,i) => {
        const vec = m.HEAPF32.slice((values >> 2) + i*5, (values >> 2) + (i+1)*5);
        const start = (policies >> 2) + i*(area+1);
        const policy = m.HEAPF32.slice(start,start+area+1);
        return [vec[0],vec[1],vec[4],...policy];
      });
    }
    const single = [];
    m.HEAP32.set(board,stones >> 2);
    for (const player of [1,2]) {
      m.HEAP32[players >> 2] = player;
      single.push((await evaluate(1))[0]);
    }
    for (let i = 0; i < count; i++) {
      m.HEAP32.set(board,(stones >> 2) + i*area);
      m.HEAP32[(players >> 2) + i] = 1 + i%2;
    }
    const batched = await evaluate(count);
    const differences = batched.map((row,i) => Math.max(...row.map((v,j) => Math.abs(v - single[i%2][j]))));
    self.postMessage({type,requestId,result:differences});
  } catch (error) {
    self.postMessage({type:'error',requestId,message:error.message});
  } finally {
    for (const ptr of [stones,players,policies,values]) m._free(ptr);
  }
};
