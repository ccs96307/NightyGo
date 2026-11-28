// Named presets follow KataGo's rules.cpp. Unspecified records use NightyGo's
// engine default, positional superko with multi-stone suicide disabled.
export function moveRules(name = '') {
  const key = name.trim().toLowerCase().replace(/[\s_-]/g, '');
  if (['japanese','korean','chinese','ancientarea','ancientterritory','stonescoring'].includes(key))
    return {ko:'simple', suicide:false};
  if (['nz','newzealand','aga','agabutton','bga','french'].includes(key))
    return {ko:'situational', suicide:key === 'nz' || key === 'newzealand', button:key === 'agabutton'};
  return {ko:'positional', suicide:['tromptaylor','goe','ing'].includes(key)};
}

export function historyEntry(board, toPlay) {
  return {key:board.map(row => row.join('')).join(''), toPlay};
}

export function recordTurn(history, board, nextPlayer, passed, rules) {
  const claimed = history.at(-1)?.buttonClaimed || false;
  if (!claimed && passed && rules.button) history.length = 0;
  const entry = historyEntry(board,nextPlayer);
  if (claimed || (passed && rules.button)) entry.buttonClaimed = true;
  history.push(entry);
}

export function setHistoryPlayer(history, player) {
  const state = history.at(-1);
  if (state.toPlay !== player) {
    state.toPlay = player;
    if (history.length > 1) state.simpleKoCleared = true;
  }
}

function adjacent(x, y, n) {
  return [[x-1,y],[x+1,y],[x,y-1],[x,y+1]].filter(([a,b]) => a>=0 && b>=0 && a<n && b<n);
}

function chain(board, x, y) {
  const n = board.length, color = board[y][x];
  const stones = [[x,y]], seen = new Set([y*n+x]);
  let hasLiberty = false;
  for (let i = 0; i < stones.length; i++) {
    const [cx,cy] = stones[i];
    for (const [nx,ny] of adjacent(cx,cy,n)) {
      if (!board[ny][nx]) hasLiberty = true;
      const loc = ny*n+nx;
      if (board[ny][nx] === color && !seen.has(loc)) {
        seen.add(loc);
        stones.push([nx,ny]);
      }
    }
  }
  return {stones, hasLiberty};
}

// Imported SGF may document repeated states (problem diagrams and exceptional
// plays). Passing history enforces repetition for newly chosen moves and PVs.
export function playMove(grid, color, x, y, rules, history = null) {
  const n = grid.length, opponent = 3-color;
  if (!Number.isInteger(x) || !Number.isInteger(y) || x<0 || y<0 || x>=n || y>=n || grid[y][x]) throw Error('Illegal move');
  const next = grid.map(row => row.slice());
  next[y][x] = color;
  const captured = [], selfCaptured = [];
  for (const [nx,ny] of adjacent(x,y,n)) {
    if (next[ny][nx] !== opponent) continue;
    const group = chain(next,nx,ny);
    if (!group.hasLiberty) {
      for (const [gx,gy] of group.stones) next[gy][gx] = 0;
      captured.push(...group.stones);
    }
  }
  const placed = chain(next,x,y);
  if (!placed.hasLiberty) {
    if (!rules.suicide || placed.stones.length === 1) throw Error('Illegal move');
    for (const [gx,gy] of placed.stones) next[gy][gx] = 0;
    selfCaptured.push(...placed.stones);
  }
  if (history) {
    const {key} = historyEntry(next, opponent);
    const matches = state => state.key === key && (rules.ko === 'positional' || state.toPlay === opponent);
    const repeated = rules.ko === 'simple' ? history.length>=2 && !history.at(-1).simpleKoCleared && matches(history.at(-2)) : history.some(matches);
    if (repeated) throw Error('Illegal repetition');
  }
  return {grid:next, captured, selfCaptured};
}
