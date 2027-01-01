// Exercise the single-thread API used by NightyGo with a real model.
// node scripts/check-web-eval.cjs <model.bin.gz>
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const os = require('node:os');
const path = require('node:path');

async function check() {
  const assets = path.resolve(__dirname, '../web/assets/engine');
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'nightygo-eval-'));
  try {
    // The browser classic script supports CommonJS. Our web/ package uses ESM.
    const commonJs = path.join(scratch, 'kataeval.cjs');
    fs.copyFileSync(path.join(assets, 'kataeval.js'), commonJs);
    const m = await require(commonJs)({locateFile: filename => path.join(assets, filename)});
    m.ccall('kgeSetForceCpu', null, ['number'], [1]);
    const model = fs.readFileSync(process.argv[2]);
    m.FS.writeFile('/model.bin.gz', model);
    assert.equal(await m.ccall('kgeLoad', 'number', ['string', 'number'], ['/model.bin.gz', 9], {async: true}), 1);
    // Paired prefetch must never change Eigen's batch-dependent arithmetic.
    const prefetchStats = () => JSON.parse(m.ccall('kgeTreePrefetchStats', 'string', [], []));
    assert.equal(prefetchStats().enabled, false);
    assert.equal(m.ccall('kgeSetTreePrefetch', 'number', ['number'], [1]), 0);
    const policy = m._malloc(82 * 4);
    const value = m._malloc(5 * 4);
    const owner = m._malloc(81 * 4);
    // Make immediate reuse visible even when the owner allocation is at the top of the heap.
    const guard = m._malloc(24);
    for (const toPlay of [1, 2]) {
      const args = [0, 0, 0, toPlay, 30, 0, policy, value, owner];
      assert.equal(await m.ccall('kgeEvalSeq', 'number', args.map(() => 'number'), args, {async: true}), 1);
      const other = m._malloc(81 * 4);
      assert.notEqual(other, owner, 'kgeEvalSeq freed its caller-owned ownership buffer');
      m._free(other);
      const [whiteLogit, blackLogit] = m.HEAPF32.subarray(value >> 2, (value >> 2) + 2);
      assert.ok(whiteLogit > blackLogit, 'white should be favored at +30 komi for either side to move');
      for (const point of m.HEAPF32.subarray(owner >> 2, (owner >> 2) + 81)) {
        assert.ok(Number.isFinite(point) && Math.abs(point) <= 1, 'ownership must be normalized');
      }
    }
    const locations = m._malloc(64 * 4), operations = m._malloc(64 * 4), board = m._malloc(81 * 4);
    function select(events, player, komi = 6.5, rules = '', handicap = 0) {
      m.HEAP32.set(events.map(e => e[1]), locations >> 2);
      m.HEAP32.set(events.map(e => e[0]), operations >> 2);
      const ok = m.ccall('kgeSetPosition', 'number', [...Array(5).fill('number'),'string','number'],
        [locations, operations, events.length, player, komi, rules, handicap]);
      assert.ok(ok, m.ccall('kgeError', 'string', [], []));
      return ok;
    }
    async function evaluate(player) {
      const args = [0, 0, -1, player, 6.5, board, policy, value, owner];
      assert.equal(await m.ccall('kgeEvalSeq', 'number', args.map(() => 'number'), args, {async: true}), 1);
    }
    // A mixed-colour SGF setup gives black a one-stone ko capture at C7.
    const setup = [[4,2],[4,10],[4,12],[5,11],[5,19],[5,21],[5,29],[6,0]];
    const capture = [...setup, [1,20]];
    select(capture, 2);
    await evaluate(2);
    assert.equal(m.HEAP32[(board >> 2) + 11], 0);
    assert.equal(m.HEAP32[(board >> 2) + 20], 1);
    assert.equal(m.HEAPF32[(policy >> 2) + 11], -Infinity, 'ko recapture suggested');

    // White passes, then PL[W] restores white to play. Simple ko has expired;
    // positional superko must still prevent recreating the starting diagram.
    select([...capture, [2,-1], [0,2]], 2);
    await evaluate(2);
    assert.equal(m.HEAPF32[(policy >> 2) + 11], -Infinity, 'older ko history was forgotten');

    // PL changes the side to move without erasing earlier ko hashes. Japanese
    // and Chinese simple ko permit the delayed recapture. Under positional or
    // situational superko the initial board would recur with Black to move.
    for (const [rules, legal] of [['Japanese',true],['Chinese',true],['AGA',false],
      ['New Zealand',false],['Tromp-Taylor',false],['Chinese-OGS',false]]) {
      assert.equal(select([...capture, [2,-1], [0,2]], 2, 6.5, rules), 1);
      await evaluate(2);
      assert.equal(Number.isFinite(m.HEAPF32[(policy >> 2) + 11]), legal, rules);
    }
    assert.equal(select([...capture,[2,-1],[0,2]], 2, 6.5, 'Club rules unknown'), 2);
    await evaluate(2);
    assert.equal(m.HEAPF32[(policy >> 2) + 11], -Infinity, 'unknown RU failed default superko');

    // A mid-game AE/AW setup starts a new diagram, freeing this very same capture.
    select([...capture, [3,10], [5,10], [4,10], [6,0], [0,2]], 2);
    await evaluate(2);
    assert.equal(m.HEAP32[(board >> 2) + 10], 1);
    assert.ok(Number.isFinite(m.HEAPF32[(policy >> 2) + 11]), 'edited diagram kept old superko ban');
    const counts = m._malloc(8), rates = m._malloc(8), leads = m._malloc(8), pv = m._malloc(24 * 4), pvLength = m._malloc(4);
    async function step(move, visits) {
      const args = [move, visits, 10000, counts, rates, pv, 24, pvLength, leads];
      const ok = await m.ccall('kgeSearchStep', 'number', args.map(() => 'number'), args, {async:true});
      assert.ok(ok, m.ccall('kgeError', 'string', [], []));
      return {visits:m.HEAP32[counts >> 2], root:m.HEAP32[(counts >> 2)+1], winrate:m.HEAPF32[rates >> 2],
        rootWinrate:m.HEAPF32[(rates >> 2)+1], scoreLead:m.HEAPF32[leads >> 2], rootScoreLead:m.HEAPF32[(leads >> 2)+1],
        pv:Array.from(m.HEAP32.subarray(pv >> 2, (pv >> 2) + m.HEAP32[pvLength >> 2]))};
    }
    select([], 1);
    const balanced = await step(-2, 8);
    assert.ok(balanced.winrate > 0.05 && balanced.winrate < 0.95, 'ordinary 9x9 position should be competitive');
    assert.ok(Number.isFinite(balanced.scoreLead));
    assert.ok(m._kgeRootOrder(board, 81) > 0);
    assert.equal(m.HEAP32[board >> 2], balanced.pv[0], 'free search PV and recommendation disagree');
    // The same root survives repeated requests, including after stopping and resuming.
    await step(20,1);
    const first = await step(20,8), second = await step(20,8);
    assert.equal(first.visits, 9);
    assert.equal(second.visits, 17);
    assert.equal(second.root, balanced.root);
    assert.equal(second.pv[0], 20);
    assert.ok(second.pv.length >= 2);
    const other = await step(60,2);
    assert.equal(other.visits, 2);
    assert.equal(other.root, balanced.root);
    assert.equal(other.rootWinrate, balanced.rootWinrate, 'forced alternatives changed the root winrate');
    assert.equal(other.rootScoreLead, balanced.rootScoreLead, 'forced alternatives changed the root point lead');
    // Promote the played continuation and keep its real subtree (and reply).
    select([[1,20]], 2);
    const promoted = await step(-2,0);
    assert.equal(promoted.root, 17);
    assert.equal(promoted.pv[0], second.pv[1]);
    await step(promoted.pv[0],1);
    assert.equal((await step(-2,0)).root, 17);
    select([[1,20]], 2, 7.5);
    assert.equal((await step(-2,0)).root, 0, 'changed komi reused stale tree');
    await step(-2,1);
    select([[1,20]], 2, 7.5, 'Japanese');
    assert.equal((await step(-2,0)).root, 0, 'changed rules reused stale tree');
    await step(-2,1);
    select([[1,20]], 2, 7.5, 'Japanese', 2);
    assert.equal((await step(-2,0)).root, 0, 'changed handicap reused stale tree');
    select([[4,20],[6,0],[0,2]], 2);
    assert.equal((await step(-2,0)).root, 0, 'setup edit reused a played-move tree');
    // Passing after a pass ends this sharp position. Both Q and backed-up
    // point lead must use the player at the original root, for either colour.
    for (const player of [1,2]) {
      select([[3-player,-1]], player, 30);
      const lastPass = await step(-1,8);
      assert.equal(lastPass.winrate, player === 2 ? 1 : 0);
      assert.equal(lastPass.scoreLead, player === 2 ? 30 : -30);
      assert.deepEqual(lastPass.pv, [-1]);
    }
    // Unrestricted upstream root search. Compare this build with an independent
    // native KataGo JSON analysis, then promote a real subtree and invalidate it on a rule edit.
    const played = [[1,21],[2,58],[1,47]]; // B D7, W E3, B C4 on 9x9.
    select(played, 2, 6.5, 'Chinese');
    const kata = async visits => m.ccall('kgeKataStep','number',['number'],[visits],{async:true});
    const snapshot = () => JSON.parse(m.ccall('kgeKataSnapshot','string',[],[]));
    assert.equal(await kata(1), 1);
    assert.equal(snapshot().moveInfos.length, 0, 'first root evaluation fabricated searched alternatives');
    assert.equal(await kata(7), 8);
    assert.equal(await kata(24), 32);
    assert.equal(await kata(96), 128);
    const {rootInfo, moveInfos, ownership} = snapshot();
    assert.equal(rootInfo.visits, 128);
    const stats = prefetchStats();
    assert.ok(stats.singles > 0 && !stats.enabled);
    assert.equal(stats.pairs + stats.hits + stats.pending, 0);
    assert.equal(ownership.length, 81);
    assert.ok(moveInfos.every((m,i) => m.order === i && m.pv[0] === m.move && m.visits > 0));
    const modelHash = createHash('sha256').update(model).digest('hex');
    if (modelHash === 'f5d32604e3675c480c7c8f6aa579a1ea857135628a0afccc8fa56330fbacd38d') {
      // Pinned upstream C++ analysis, Eigen FP32, exact NN dimensions, fixed
      // symmetry 0, 1 search/analysis thread, forDeterministicTesting=true,
      // KaTrain's 0.04 wideRootNoise and conservativePass=true. White to move.
      const reference = [
        ['D5',85,0.576814690,1.16425290,'D5 D4 E4 E5 E6 F5 D6 F6 E7 F7 B5 B4 C5'],
        ['D6',11,0.503621075,0.11804742,'D6 E6 D5 C7 F6 E5'],
        ['E6',10,0.526945221,0.25330036,'E6 D6 E7 E5 F5'],
        ['F6',9,0.525774340,0.15218591,'F6 G4 E5 D5'],
        ['F5',7,0.480909649,-0.37109067,'F5 G7 G6'],
        ['D4',1,0.412067890,-1.18708026,'D4'],
        ['E5',1,0.407717317,-1.18871689,'E5'],
        ['G4',1,0.401087716,-1.09675789,'G4'],
      ];
      assert.ok(Math.abs(rootInfo.winrate - 0.561432441) < 0.00002);
      assert.ok(Math.abs(rootInfo.scoreLead - 0.911843877) < 0.0002);
      reference.forEach(([move,visits,rate,lead,pv], i) => {
        const actual = moveInfos[i];
        assert.equal(actual.move, move);
        assert.equal(actual.visits, visits);
        assert.deepEqual(actual.pv, pv.split(' '));
        assert.ok(Math.abs(actual.winrate - rate) < 0.00002, move + ' winrate');
        assert.ok(Math.abs(actual.scoreLead - lead) < 0.0002, move + ' score lead');
      });
    }
    const best = moveInfos[0];
    const loc = best.move === 'pass' ? -1 : (9-Number(best.move.slice(1)))*9 + 'ABCDEFGHJ'.indexOf(best.move[0]);
    const continuation = [...played,[2,loc]];
    select(continuation, 1, 6.5, 'Chinese');
    assert.equal(await kata(0), best.visits);
    assert.equal(await kata(2), best.visits+2);
    select(continuation, 1, 6.5, 'Japanese');
    assert.equal(await kata(0), 0);
    [counts, rates, leads, pv, pvLength].forEach(ptr => m._free(ptr));
    [locations, operations, board].forEach(ptr => m._free(ptr));
    [guard, owner, value, policy].forEach(ptr => m._free(ptr));
    console.log('PASS real model: black and white perspective, ownership range, buffer lifetime, SGF setup, superko, retained visits, upstream KataGo analysis, complete PV and subtree promotion');
  } finally {
    fs.rmSync(scratch, {recursive: true, force: true});
  }
}
check().catch(error => { console.error(error); process.exitCode = 1; });
