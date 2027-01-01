import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {readPosition} from './parity-fixture.mjs';

export async function regressionPositions() {
  const dir = new URL('fixtures/tree/', import.meta.url);
  const names = (await readdir(dir)).filter(f => f.endsWith('.sgf')).sort();
  assert.ok(names.length >= 6, 'Missing tree fixtures');
  return Promise.all(names.map(name => readPosition(fileURLToPath(new URL(name, dir)))));
}

// Compare the raw JSON bytes, including the full policy ranking, visits, PV,
// estimates and ownership map, not just rounded top-N values in the UI.
export function compareFrames(reference, actual, visits, label) {
  assert.equal(reference.length, visits, label+' serial frame count');
  assert.equal(actual.length, visits, label+' frame count');
  const digest = createHash('sha256');
  for (let i = 0; i < visits; ++i) {
    if (actual[i] !== reference[i]) {
      assert.deepEqual(JSON.parse(actual[i]), JSON.parse(reference[i]), label+' visit '+(i+1));
      assert.fail(label+' serialized JSON differs on visit '+(i+1));
    }
    digest.update(actual[i]+'\n');
  }
  return digest.digest('hex');
}
