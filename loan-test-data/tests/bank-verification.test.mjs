import assert from 'node:assert/strict';
import { test } from 'node:test';

import { waitForLinkedBank } from '../services/bank-verification.mjs';

test('waits for the linked bank to reach COMPLETE', async () => {
  const state = { userId: 'qa-user', bankId: 'qa-bank' };
  const { deps, reads, delays } = bankResponses(['PENDING', 'COMPLETE']);

  await waitForLinkedBank.run(state, deps);

  assert.equal(state.bankName, 'Tartan Bank');
  assert.deepEqual(reads, ['PENDING', 'COMPLETE']);
  assert.deepEqual(delays, [3000]);
});

test('fails after forty reads when the linked bank stays pending', async () => {
  const state = { userId: 'qa-user', bankId: 'qa-bank' };
  const { deps, reads, delays } = bankResponses(Array(40).fill('PENDING'));

  await assert.rejects(waitForLinkedBank.run(state, deps), {
    code: 'unexpected_state',
    message: 'The linked bank did not reach COMPLETE.',
  });

  assert.equal(state.bankName, undefined);
  assert.equal(reads.length, 40);
  assert.deepEqual(delays, Array(39).fill(3000));
});

function bankResponses(statuses) {
  const reads = [];
  const delays = [];
  const deps = {
    async request(service, method, path, { query }) {
      assert.deepEqual([service, method, path], ['bv', 'GET', '/status']);
      assert.equal(query.userId, 'qa-user');
      assert.equal(query.bankId, 'qa-bank');
      assert.ok(reads.length < statuses.length, 'Unexpected bank status read');
      const status = statuses[reads.length];
      reads.push(status);
      return {
        banks: [
          { id: 'other-bank', status: 'COMPLETE', institutionName: 'Other Bank' },
          { id: 'qa-bank', status, institutionName: 'Tartan Bank' },
        ],
      };
    },
    async pause(milliseconds) {
      delays.push(milliseconds);
    },
  };
  return { deps, reads, delays };
}
