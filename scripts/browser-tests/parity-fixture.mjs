import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {basename} from 'node:path';
import {parseSgf} from '../../web/sgf-core.js';
import {engineRecord, replayPath, sgfBoardSize} from '../../web/sgf-position.js';

// SHA-256 of the compressed official networks. A truncated test network may
// retain the original model's internal name, so filenames cannot identify it.
export const b11 = 'cfe9842343f43ca2317301c7f53262fbae8f5309bc909576c45d1321a12b7c33';
export const b6 = 'f5d32604e3675c480c7c8f6aa579a1ea857135628a0afccc8fa56330fbacd38d';

export const defaultFixture = fileURLToPath(new URL('./fixtures/candidate-comparison.sgf',import.meta.url));
export async function readPosition(file=defaultFixture) {
  const bytes = await readFile(file);
  const [root] = parseSgf(bytes.toString('utf8')), nodes = [root];
  while (nodes.at(-1).children.length) nodes.push(nodes.at(-1).children[0]);
  return {name:basename(file),sgfSha256:createHash('sha256').update(bytes).digest('hex'),
    size:sgfBoardSize(root),toPlay:replayPath(nodes).toPlay,moves:engineRecord(nodes),
    komi:Number(root.props.KM?.[0]??6.5),rules:root.props.RU?.[0]??'',handicap:Number(root.props.HA?.[0]??0)};
}

export function canonicalRules(raw) {
  if (typeof raw === 'string') {
    const text=raw.trim();
    if (!text.startsWith('{')) return text.toLowerCase();
    raw=JSON.parse(text);
  }
  // KataGo's rule object is flat; key order is immaterial, values are not.
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw Error('Invalid rules');
  const compact=JSON.stringify(Object.fromEntries(Object.entries(raw).sort(([a],[b])=>a.localeCompare(b))));
  // This full descriptor is what KaTrain forwards when RU contains the
  // Chinese-OGS preset as JSON. A partial or different object stays distinct.
  const ogs='{"friendlyPassOk":true,"hasButton":false,"ko":"POSITIONAL","scoring":"AREA","suicide":false,"tax":"NONE","whiteHandicapBonus":"N"}';
  return compact===ogs ? 'chinese-ogs' : compact;
}
