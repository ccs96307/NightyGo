import {playMove, recordTurn} from './move-legality.js';

// Keep a snapshot so a deeper engine update cannot change the line mid-replay.
export function variationFrames(grid, player, pv, rules, history) {
  const size = grid.length, states = history.slice();
  const frames = [{grid, labels:new Map()}];
  for (const loc of pv) {
    if (!Number.isInteger(loc) || loc < -1 || loc >= size*size) break;
    const labels = new Map(frames.at(-1).labels);
    if (loc !== -1) {
      let move;
      try { move = playMove(grid,player,loc%size,Math.floor(loc/size),rules,states); }
      catch { break; }
      grid = move.grid;
      labels.set(loc, frames.length);
      for (const [x,y] of [...move.captured, ...move.selfCaptured]) labels.delete(y*size+x);
    }
    frames.push({grid,labels,loc,player});
    player = 3-player;
    recordTurn(states,grid,player,loc === -1,rules);
  }
  return frames;
}
