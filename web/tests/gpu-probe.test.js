import test from 'node:test';
import assert from 'node:assert/strict';
import {requestGpuAdapter} from '../gpu-probe.js';

test('retries a cold GPU instead of accepting the first null', async () => {
  const calls = [], delays = [], hardware = {};
  const result = await requestGpuAdapter({
    async requestAdapter(options) {
      calls.push(options?.powerPreference);
      return calls.length === 3 ? hardware : null;
    },
  }, ms => delays.push(ms));
  assert.equal(result, hardware);
  assert.deepEqual(calls, ['high-performance', undefined, 'high-performance']);
  assert.deepEqual(delays, [250]);
});

test('a working default adapter is accepted when the preferred adapter fails', async () => {
  const hardware = {};
  const result = await requestGpuAdapter({
    async requestAdapter(options) {
      if (options) throw Error('Preference unavailable');
      return hardware;
    },
  }, () => assert.fail('Should not need a retry'));
  assert.equal(result, hardware);
});

test('stops retrying absent adapters and preserves browser errors', async () => {
  let calls = 0;
  const gpu = {requestAdapter() { calls++; return null; }};
  assert.equal(await requestGpuAdapter(gpu, () => {}), null);
  assert.equal(calls, 6);
  await assert.rejects(requestGpuAdapter({
    requestAdapter() { throw Error('Device unavailable'); },
  }, () => {}), /Device unavailable/);
});
