const BLACK = 1, WHITE = 2;
const neighbors = (x, y, n) => [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]].filter(([a, b]) => a >= 0 && b >= 0 && a < n && b < n);

function emptyRegions(board, groupAt, groups) {
  const n = board.length;
  const regions = [], regionAt = Array.from({length: n}, () => Array(n).fill(-1));
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (board[y][x] || regionAt[y][x] >= 0) continue;
    const id = regions.length, points = [], border = new Set(), stack = [[x, y]];
    let boundarySides = 0, stoneBoundarySides = 0;
    regionAt[y][x] = id;
    while (stack.length) {
      const [cx, cy] = stack.pop(); points.push([cx, cy]);
      const adjacent = neighbors(cx, cy, n); boundarySides += 4 - adjacent.length;
      for (const [nx, ny] of adjacent) {
        if (board[ny][nx]) { border.add(groupAt[ny][nx]); boundarySides++; stoneBoundarySides++; }
        else if (regionAt[ny][nx] < 0) { regionAt[ny][nx] = id; stack.push([nx, ny]); }
      }
    }
    const colors = new Set([...border].map(groupId => groups[groupId].color));
    const owner = colors.size === 1 ? [...colors][0] : 0;
    const touchesStones = ([x, y]) => neighbors(x, y, n).some(([nx, ny]) => board[ny][nx]);
    const enclosed = owner && (stoneBoundarySides / boundarySides >= .65 || points.every(touchesStones));
    regions.push({id, points, border, owner, color: enclosed ? owner : 0});
  }
  return regions;
}

// A simple ko has an exact one-stone reversal. Comparing the preceding board
// distinguishes an immediate ko from a similar setup shape or a ko after a pass.
function immediateKo(board, previous, groups, groupAt, toPlay) {
  if (!previous || previous === board) return null;
  const n = board.length;
  let captured = -1, placed = -1;
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (board[y][x] === previous[y][x]) continue;
    if (captured < 0 && previous[y][x] === toPlay && !board[y][x]) captured = y*n+x;
    else if (placed < 0 && !previous[y][x] && board[y][x] === 3-toPlay) placed = y*n+x;
    else return null;
  }
  if (captured < 0 || placed < 0) return null;
  const capturedNeighbors = neighbors(captured % n, Math.floor(captured / n), n);
  if (capturedNeighbors.some(([x,y]) => board[y][x] !== 3-toPlay)) return null;
  const capturable = new Set(capturedNeighbors.map(([x,y]) => groupAt[y][x])
    .filter(id => groups[id].liberties.size === 1));
  const group = groups[groupAt[Math.floor(placed / n)][placed % n]];
  return group.stones.length === 1 && capturable.size === 1 && capturable.has(group.id)
    ? {point:captured, group:group.id} : null;
}

function classifyFights(board, previous, toPlay, groups, groupAt, alive, regions) {
  const n = board.length;
  const ko = immediateKo(board, previous, groups, groupAt, toPlay);
  const marks = new Map(), seki = new Set();
  if (ko) marks.set(ko.point, 'ko');
  const tight = groups.filter(g => !alive.has(g.id) && g.id !== ko?.group && g.liberties.size === 2);
  const privateEyes = new Map();
  for (const region of regions) {
    if (region.points.length !== 1 || region.border.size !== 1) continue;
    const [x,y] = region.points[0];
    privateEyes.set(y*n+x, [...region.border][0]);
  }
  // Two shared liberties, or a shared liberty and one private eye per chain,
  // are common mutual-life shapes. Other fights are left for the players.
  for (const b of tight.filter(g => g.color === BLACK)) for (const w of tight.filter(g => g.color === WHITE)) {
    const shared = [...b.liberties].filter(p => w.liberties.has(p));
    if (!shared.length || shared.some(p => marks.get(p) === 'ko')) continue;
    if (shared.length === 1 && ![b,w].every(g => [...g.liberties].some(p => privateEyes.get(p) === g.id))) continue;
    seki.add(b.id); seki.add(w.id);
    for (const p of shared) marks.set(p,'seki');
  }
  return {ko, seki, marks};
}

export function estimateRulePosition(board, komi = 6.5, previous = null, toPlay = BLACK) {
  const n = board.length, groups = [], groupAt = Array.from({length: n}, () => Array(n).fill(-1));
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (!board[y][x] || groupAt[y][x] >= 0) continue;
    const color = board[y][x], id = groups.length, stones = [], liberties = new Set(), stack = [[x, y]];
    groupAt[y][x] = id;
    while (stack.length) {
      const [cx, cy] = stack.pop(); stones.push([cx, cy]);
      for (const [nx, ny] of neighbors(cx, cy, n)) {
        if (!board[ny][nx]) liberties.add(ny * n + nx);
        else if (board[ny][nx] === color && groupAt[ny][nx] < 0) { groupAt[ny][nx] = id; stack.push([nx, ny]); }
      }
    }
    groups.push({id, color, stones, liberties});
  }

  const regions = emptyRegions(board, groupAt, groups);

  // Benson's iterative vital-eye test identifies groups alive regardless of
  // the opponent's moves. Ambiguous seki and unsettled groups stay unclassified.
  const alive = new Set();
  for (const color of [BLACK, WHITE]) {
    const activeGroups = new Set(groups.filter(g => g.color === color).map(g => g.id));
    const activeRegions = new Set(regions.filter(r => r.owner === color).map(r => r.id));
    let changed = true;
    while (changed) {
      changed = false;
      for (const regionId of [...activeRegions]) {
        const region = regions[regionId];
        if ([...region.border].some(groupId => !activeGroups.has(groupId))) { activeRegions.delete(regionId); changed = true; }
      }
      for (const groupId of [...activeGroups]) {
        const vitalCount = [...activeRegions].filter(regionId => regions[regionId].points.every(([x, y]) => neighbors(x, y, n).some(([nx, ny]) => groupAt[ny][nx] === groupId))).length;
        if (vitalCount < 2) { activeGroups.delete(groupId); changed = true; }
      }
    }
    for (const groupId of activeGroups) alive.add(groupId);
  }

  const {ko, seki, marks} = classifyFights(board, previous, toPlay, groups, groupAt, alive, regions);
  const deadStones = Array(n * n).fill(false), deadGroups = [];
  for (const group of groups) {
    if (alive.has(group.id) || seki.has(group.id) || group.id === ko?.group || !group.liberties.size || group.liberties.size > 2) continue;
    const opponent = 3 - group.color;
    const enclosedLiberties = [...group.liberties].every(point => {
      const x = point % n, y = Math.floor(point / n), adjacent = neighbors(x, y, n).map(([nx, ny]) => groupAt[ny][nx]).filter(id => id >= 0);
      return adjacent.some(id => groups[id].color === opponent && alive.has(id)) && !adjacent.some(id => groups[id].color === group.color && alive.has(id));
    });
    if (enclosedLiberties) { deadGroups.push(group); for (const [x, y] of group.stones) deadStones[y * n + x] = true; }
  }

  let unsettled = 0;
  for (const g of groups) {
    if (alive.has(g.id) || seki.has(g.id) || g.id === ko?.group || deadGroups.includes(g) || g.liberties.size > 2) continue;
    const contested = [...g.liberties].filter(point => neighbors(point % n, Math.floor(point / n), n)
      .some(([x,y]) => board[y][x] === 3-g.color));
    if (!contested.length) continue;
    unsettled++;
    for (const p of contested) if (!marks.has(p)) marks.set(p, 'unsettled');
  }

  const ownership = Array(n * n).fill(0);
  let black = 0, white = komi;
  const scoringBoard = deadGroups.length ? board.map(row => row.slice()) : board;
  for (const group of deadGroups) {
    for (const [x, y] of group.stones) scoringBoard[y][x] = 0;
  }
  for (const group of groups) {
    if (deadGroups.includes(group)) continue;
    if (group.color === BLACK) black += group.stones.length;
    else white += group.stones.length;
  }
  const scoringRegions = deadGroups.length ? emptyRegions(scoringBoard, groupAt, groups) : regions;
  for (const region of scoringRegions) {
    if (!region.color) continue;
    for (const [x,y] of region.points) {
      const point = y*n+x;
      if (marks.has(point)) continue;
      ownership[point] = region.color === BLACK ? 1 : -1;
      if (region.color === BLACK) black++; else white++;
    }
  }

  // Fill in only open points with a clear, nearby influence advantage. These
  // are marked separately from enclosed territory and never treated as certain.
  if (groups.some(g => g.color === BLACK && !deadGroups.includes(g)) && groups.some(g => g.color === WHITE && !deadGroups.includes(g))) {
    const distances = [null, Array(n * n).fill(Infinity), Array(n * n).fill(Infinity)];
    for (const color of [BLACK, WHITE]) {
      const distance = distances[color], queue = [];
      for (const group of groups) if (group.color === color && !deadGroups.includes(group)) for (const [x, y] of group.stones) { const point = y * n + x; if (distance[point] !== 0) { distance[point] = 0; queue.push(point); } }
      for (let i = 0; i < queue.length; i++) { const point = queue[i], x = point % n, y = Math.floor(point / n); for (const [nx, ny] of neighbors(x, y, n)) { const next = ny * n + nx; if (distance[next] > distance[point] + 1) { distance[next] = distance[point] + 1; queue.push(next); } } }
    }
    const reach = Math.max(3, Math.floor(n / 3));
    for (let point = 0; point < n * n; point++) {
      const x = point % n, y = Math.floor(point / n);
      if (scoringBoard[y][x] || ownership[point] || marks.has(point)) continue;
      const b = distances[BLACK][point], w = distances[WHITE][point];
      if (Math.min(b, w) <= reach && Math.abs(b - w) >= 2) {
        const owner = b < w ? BLACK : WHITE; ownership[point] = owner === BLACK ? 2 : -2;
        if (owner === BLACK) black++; else white++;
      }
    }
  }

  const diff = Math.abs(black - white);
  return {fightMarks:marks, sekiGroups:seki.size, koCount:Number(Boolean(ko)), unsettledGroups:unsettled, ownership, deadStones, deadGroupCount: deadGroups.length, black, white, komi, diff, winner: diff === 0 ? '0' : black > white ? 'B' : 'W'};
}
