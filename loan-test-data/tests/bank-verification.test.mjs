import assert from 'node:assert/strict';
import { test } from 'node:test';

import { waitForLinkedBank } from '../services/bank-verification.mjs';

test('waits for the linked bank to reach COMPLETE', async () => {
  const state = { userId: 'qa-user', bankId: 'qa-bank' };
  const { deps, reads, delays } = bankResponses(['PENDING', 'COMPLETE']);

  await waitForLinkedBank(state, deps);

  assert.deepEqual(reads, ['PENDING', 'COMPLETE']);
  assert.deepEqual(delays, [2000]);
});

test('fails after fifteen reads when the linked bank stays pending', async () => {
  const state = { userId: 'qa-user', bankId: 'qa-bank' };
  const { deps, reads, delays } = bankResponses(Array(15).fill('PENDING'));

  await assert.rejects(waitForLinkedBank(state, deps), {
    code: 'unexpected_state',
    message: 'The linked bank did not reach COMPLETE.',
  });

  assert.equal(reads.length, 15);
  assert.deepEqual(delays, Array(14).fill(2000));
});

function bankResponses(statuses) {
  const reads = [];
  const delays = [];
  const deps = {
    async call(service, method, path, { query }) {
      assert.deepEqual([service, method, path], ['bv', 'GET', '/status']);
      assert.equal(query.userId, 'qa-user');
      assert.equal(query.bankId, 'qa-bank');
      assert.ok(reads.length < statuses.length, 'Unexpected bank status read');
      const status = statuses[reads.length];
      reads.push(status);
      return {
        banks: [
          { id: 'other-bank', status: 'COMPLETE' },
          { id: 'qa-bank', status },
        ],
      };
    },
    async pause(milliseconds) {
      delays.push(milliseconds);
    },
  };
  return { deps, reads, delays };
}
