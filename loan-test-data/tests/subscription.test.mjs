import assert from 'node:assert/strict';
import { test } from 'node:test';

import { confirmMembership } from '../services/subscription.mjs';

test('waits for an active CB+ membership', async () => {
  const { deps, reads, delays } = membershipResponses(['pending', 'active']);

  await confirmMembership.run({ userId: 'qa-user' }, deps);

  assert.deepEqual(reads, ['pending', 'active']);
  assert.deepEqual(delays, [2000]);
});

test('fails after five reads without an active CB+ membership', async () => {
  const { deps, reads, delays } = membershipResponses(Array(5).fill('pending'));

  await assert.rejects(confirmMembership.run({ userId: 'qa-user' }, deps), {
    code: 'unexpected_state',
    message: 'An active CB+ membership was not confirmed.',
  });

  assert.equal(reads.length, 5);
  assert.deepEqual(delays, Array(4).fill(2000));
});

function membershipResponses(statuses) {
  const reads = [];
  const delays = [];
  const deps = {
    async request(service, method, path, { query }) {
      assert.deepEqual([service, method, path], ['subscription', 'GET', '/subscription/v2/status']);
      assert.equal(query.userId, 'qa-user');
      assert.ok(reads.length < statuses.length, 'Unexpected subscription status read');
      const subscriptionStatus = statuses[reads.length];
      reads.push(subscriptionStatus);
      return { statusCode: 0, subscriptionType: 'CB-Plus', subscriptionStatus };
    },
    async pause(milliseconds) {
      delays.push(milliseconds);
    },
  };
  return { deps, reads, delays };
}
