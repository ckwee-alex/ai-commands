import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setTimeout as pause } from 'node:timers/promises';

import { poll } from '../catalog-support.mjs';

test('the poll deadline stops an in-flight status read', { timeout: 1000 }, async () => {
  let reads = 0;
  await assert.rejects(poll(async (signal) => {
    reads++;
    await pause(2000, undefined, { signal });
    return false;
  }, { pause, attempts: 2, interval: 10, message: 'The state is still pending.' }), {
    code: 'unexpected_state', message: 'The state is still pending.',
  });
  assert.equal(reads, 1);
});
