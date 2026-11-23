import assert from 'node:assert/strict';
import { test } from 'node:test';

import { confirmMembership } from '../services/subscription-platform.mjs';

test('waits when Subscription Platform has no membership yet', async () => {
  const { deps, reads, delays } = membershipResponses(['missing', 'ACTIVE']);

  await confirmMembership({ userId: 'qa-user' }, deps);

  assert.deepEqual(reads, ['missing', 'ACTIVE']);
  assert.deepEqual(delays, [2000]);
});

test('fails after five reads without an active CB+ membership', async () => {
  const { deps, reads, delays } = membershipResponses(Array(5).fill('missing'));

  await assert.rejects(confirmMembership({ userId: 'qa-user' }, deps), {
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
    async call(service, method, path, { query, headers, statuses: allowedStatuses }) {
      assert.deepEqual([service, method, path], ['subscriptionPlatform', 'GET', '/subscription/status']);
      assert.deepEqual(query, { userId: 'qa-user' });
      assert.equal(headers['x-source'], 'mobileapi');
      assert.deepEqual(allowedStatuses, [200, 404]);
      assert.ok(reads.length < statuses.length, 'Unexpected subscription status read');
      const status = statuses[reads.length];
      reads.push(status);
      if (status === 'missing') return { errorCode: 'ERR_SUBSCRIPTION_NOT_FOUND' };
      return { planCode: 'CB-Plus', status };
    },
    async pause(milliseconds) {
      delays.push(milliseconds);
    },
  };
  return { deps, reads, delays };
}
