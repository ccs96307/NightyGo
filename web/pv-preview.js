// Keep a snapshot so a deeper engine update cannot change the line mid-replay.
export function variationFrames(grid, player, pv, applyMove, previousBoard = null) {
  const size = grid.length;
  const frames = [{grid, labels: new Map()}];
  for (const loc of pv) {
    if (!Number.isInteger(loc) || loc < -1 || loc >= size * size) break;
    let next = grid;
    const labels = new Map(frames.at(-1).labels);
    if (loc !== -1) {
      try {
        const move = applyMove(grid, player, loc % size, Math.floor(loc / size), true, previousBoard);
        next = move.grid;
        for (const [x, y] of move.captured) labels.delete(y * size + x);
      } catch {
        break;
      }
      labels.set(loc, frames.length);
    }
    frames.push({grid: next, labels, loc, player});
    previousBoard = grid;
    grid = next;
    player = 3 - player;
  }
  return frames;
}
