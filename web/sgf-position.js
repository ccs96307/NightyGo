/** Validate and replay a single path before changing the displayed game. */
import {historyEntry, moveRules, playMove, recordTurn, setHistoryPlayer} from './move-legality.js';
const BLACK = 1, WHITE = 2;

export function sgfBoardSize(root) {
  const raw = root?.props.SZ?.[0] ?? '19';
  const match = /^(\d+)(?::(\d+))?$/.exec(raw);
  if (!match) throw Error('Invalid SGF board size');
  const n = Number(match[1]);
  if (n < 2 || n > 25 || (match[2] !== undefined && Number(match[2]) !== n)) {
    throw Error('Unsupported SGF board dimensions');
  }
  return n;
}

export function decodePoint(value, size) {
  if (value.length !== 2) throw Error('Invalid SGF coordinate');
  const x = value.charCodeAt(0) - 97, y = value.charCodeAt(1) - 97;
  if (x < 0 || y < 0 || x >= size || y >= size) throw Error('SGF coordinate outside board');
  return [x, y];
}

export function expandSetup(values, size) {
  const points = [];
  for (const range of values || []) {
    const ends = range.split(':');
    if (ends.length > 2) throw Error('Invalid SGF point range');
    const [x1, y1] = decodePoint(ends[0], size);
    const [x2, y2] = ends.length === 2 ? decodePoint(ends[1], size) : [x1, y1];
    for (let y = Math.min(y1, y2); y <= Math.max(y1, y2); y++) {
      for (let x = Math.min(x1, x2); x <= Math.max(x1, x2); x++) points.push([x, y]);
    }
  }
  return points;
}

export function isSgfPass(value, size) {
  return value === '' || (size <= 19 && value === 'tt');
}

export function replayPath(nodes) {
  const root = nodes[0];
  const size = sgfBoardSize(root);
  let board = Array.from({length: size}, () => Array(size).fill(0));
  let toPlay = Number(root.props.HA?.[0]) >= 2 ? WHITE : BLACK;
  let last = null, positionHistory = [board], koHistory = [historyEntry(board,toPlay)];
  const rules = moveRules(root.props.RU?.[0]);
  const captures = {[BLACK]: 0, [WHITE]: 0};
  for (const {props} of nodes) {
    if (props.AE || props.AB || props.AW) {
      board = board.map(row => row.slice());
      for (const [key, color] of [['AE', 0], ['AB', BLACK], ['AW', WHITE]]) {
        for (const [x, y] of expandSetup(props[key], size)) board[y][x] = color;
      }
      positionHistory = [board];
      koHistory = [historyEntry(board,toPlay)];
      last = null;
    }
    if (props.PL) {
      if (!['B', 'W'].includes(props.PL[0])) throw Error('Invalid SGF player');
      toPlay = props.PL[0] === 'W' ? WHITE : BLACK;
      setHistoryPlayer(koHistory,toPlay);
    }
    if (!props.B && !props.W) continue;
    if (props.B && props.W) throw Error('Two moves in one SGF node');
    const color = props.B ? BLACK : WHITE;
    const [value] = props.B || props.W;
    setHistoryPlayer(koHistory,color);
    if (isSgfPass(value, size)) {
      last = {color, x: null, y: null, pass: true};
    } else {
      const [x, y] = decodePoint(value, size);
      const result = playMove(board, color, x, y, rules);
      board = result.grid;
      captures[color] += result.captured.length;
      captures[3-color] += result.selfCaptured.length;
      last = {color, x, y};
    }
    toPlay = 3 - color;
    positionHistory.push(board);
    recordTurn(koHistory,board,toPlay,last.pass,rules);
  }
  return {board, toPlay, last, captures, positionHistory, koHistory};
}

// Event opcodes match the browser engine's RecordOp. The end marker keeps every
// setup node atomic, including point lists that overlap across AE/AB/AW.
export function engineRecord(nodes) {
  const size = sgfBoardSize(nodes[0]);
  const events = [];
  if (Number(nodes[0].props.HA?.[0]) >= 2) events.push({op: 0, loc: WHITE});
  for (const {props} of nodes) appendEngineNode(events, props, size);
  return events;
}

function appendEngineNode(events, props, size) {
  if (props.AE || props.AB || props.AW) {
    for (const [key, op] of [['AE', 3], ['AB', 4], ['AW', 5]]) {
      for (const [x, y] of expandSetup(props[key], size)) events.push({op, loc: y * size + x});
    }
    events.push({op: 6, loc: 0});
  }
  if (props.PL) events.push({op: 0, loc: props.PL[0] === 'W' ? WHITE : BLACK});
  if (props.B || props.W) {
    const [value] = props.B || props.W;
    const [x, y] = isSgfPass(value, size) ? [-1, 0] : decodePoint(value, size);
    events.push({color: props.B ? BLACK : WHITE, loc: y * size + x});
  }
}

// Consume each frame before advancing the iterator. Its event list grows with
// the game and postMessage snapshots it when a worker request is sent.
export function* reviewFrames(line) {
  const size = sgfBoardSize(line[0]);
  let toPlay = Number(line[0].props.HA?.[0]) >= 2 ? WHITE : BLACK;
  const moves = toPlay === WHITE ? [{op:0,loc:WHITE}] : [];
  let move = 0;
  for (const [index, node] of line.entries()) {
    const {props} = node;
    appendEngineNode(moves, props, size);
    if (props.PL) toPlay = props.PL[0] === 'W' ? WHITE : BLACK;
    if (props.B || props.W) {
      toPlay = props.B ? WHITE : BLACK;
      move++;
      yield {index, move, toPlay, moves, visible:true};
    } else if (index === 0 || props.AB || props.AW || props.AE || props.PL) {
      // A setup edit has no move number. Re-evaluate it for the baseline of
      // the following move without attributing its swing to either player.
      yield {index, move, toPlay, moves, visible:move === 0};
    }
  }
}
