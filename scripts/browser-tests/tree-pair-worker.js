// Injected only by tree-pair.mjs. Each mode gets a new WASM heap, NN cache and tree.
importScripts('assets/engine/kataeval.js');

async function run({file,modelSha256,position,enabled,visits}) {
  const {size,komi,handicap}=position;
  const adapter=await navigator.gpu?.requestAdapter({powerPreference:'high-performance'});
  if (!adapter||adapter.info.isFallbackAdapter||adapter.isFallbackAdapter)
    throw Error('Hardware WebGPU required');
  const {vendor,architecture,device,description}=adapter.info;
  if (!vendor||/swiftshader|llvmpipe|software/i.test([vendor,architecture,description].join(' ')))
    throw Error('Hardware WebGPU required');
  const m=await createKata({locateFile:name=>new URL('assets/engine/'+name,self.location.href).href});
  const error=()=>Error(m.ccall('kgeError','string',[],[]));
  const stats=()=>JSON.parse(m.ccall('kgeTreePrefetchStats','string',[],[]));
  const path='/pair.bin.gz';
  m._kgeSetTransformerRows(2);
  const bytes=await file.arrayBuffer();
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  if (Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('')!==modelSha256)
    throw Error('Expected the official B11 model');
  m.FS.writeFile(path,new Uint8Array(bytes),{canOwn:true});
  try {
    if (!await m.ccall('kgeLoad','number',['string','number'],[path,size],{async:true})) throw error();
  } finally {
    m.FS.unlink(path);
  }
  if (!m._kgeBackendIsGpu()||m._kgeInferenceBatchLimit()<2) throw Error('Two GPU rows required');
  if (m._kgeSetTreePrefetch(Number(enabled))!==Number(enabled)) throw Error('Cannot set tree prefetch');

  function prepare({moves,toPlay,rules}) {
    const len=Math.max(1,moves.length)*4;
    const locations=m._malloc(len),ops=m._malloc(len);
    try {
      m.HEAP32.set(moves.map(x=>x.loc),locations>>2);
      m.HEAP32.set(moves.map(x=>x.op??x.color),ops>>2);
      const status=m.ccall('kgeSetPosition','number',[...Array(5).fill('number'),'string','number'],
        [locations,ops,moves.length,toPlay,komi,rules,handicap]);
      if (!status) throw error();
      if (status!==1) throw Error('Unexpected rules fallback: '+rules);
      if (stats().pending!==0) throw Error('Stale prefetch rows on position change');
    } finally {
      m._free(locations);m._free(ops);
    }
  }
  async function step(count) {
    const result=await m.ccall('kgeKataStep','number',['number'],[count],{async:true});
    if (result<0) throw error();
    return result;
  }
  const stages=[];
  async function search(name,record) {
    prepare(record);
    const retained=await step(0);
    if (name==='child' ? retained<=0 : retained!==0) throw Error(name+' unexpected retained visits: '+retained);
    const frames=[];
    let last;
    for(let i=1;i<=visits;i++) {
      const count=await step(1);
      const json=m.ccall('kgeKataSnapshot','string',[],[]);
      if (!json) throw error();
      last=JSON.parse(json);
      if (count!==retained+i||last.rootInfo.visits!==count||last.ownership.length!==size*size||
          !last.ownership.every(Number.isFinite)) throw Error(name+' invalid snapshot '+i);
      frames.push(json);
    }
    const best=last.moveInfos.find(c=>c.order===0)?.move;
    if (!best) throw Error(name+' returned no recommendation');
    stages.push({name,retained,best,stats:stats(),frames});
    return best;
  }
  const best=await search('sgf',position);
  const loc=best==='pass'?-1:(size-Number(best.slice(1)))*size+'ABCDEFGHJKLMNOPQRSTUVWXYZ'.indexOf(best[0]);
  const child={...position,moves:[...position.moves,{color:position.toPlay,loc}],toPlay:3-position.toPlay};
  await search('child',child);
  await search('rules',{...child,rules:'Japanese'});
  await search('reset',{moves:[],toPlay:1,rules:position.rules});
  return {gpu:{vendor,architecture,device,description},stages};
}

self.onmessage=async ({data})=>{
  try { self.postMessage({result:await run(data)}); }
  catch(error) { self.postMessage({error:error.stack||error.message}); }
};
