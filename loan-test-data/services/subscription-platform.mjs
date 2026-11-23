import { appVersion } from '../constants.mjs';
import { poll, verify } from '../catalog-support.mjs';

const endpoints = {
  membershipStatus: '/subscription/status',
};

export async function confirmMembership(state, { call, signal, pause }) {
  await poll(async (pollSignal) => {
    const result = await call('subscriptionPlatform', 'GET', endpoints.membershipStatus, {
      headers: { 'x-source': 'mobileapi', 'x-app-version': appVersion },
      query: { userId: state.userId },
      statuses: [200, 404],
      signal: pollSignal,
    });
    if (result?.errorCode === 'ERR_SUBSCRIPTION_NOT_FOUND') return false;
    verify(result?.planCode && result.status, 'Subscription Platform did not return a membership status.');
    return result.planCode === 'CB-Plus' && result.status === 'ACTIVE';
  }, { signal, pause, attempts: 5, interval: 2000, message: 'An active CB+ membership was not confirmed.' });
}
