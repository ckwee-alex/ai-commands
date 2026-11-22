import { appVersion } from '../constants.mjs';
import { operation, verify } from '../catalog-support.mjs';

const endpoints = {
  activeLoans: (userId) => `/user/${encodeURIComponent(userId)}/active-loans/v2`,
};

export const verifyNoActiveLoans = operation('verify-no-active-loans', 'verify-withdrawal', async (state, call) => {
  const result = await call('loan', 'GET', endpoints.activeLoans(state.userId), { query: { appVersion } });
  verify(Array.isArray(result?.activeLoans) && result.activeLoans.length === 0,
    'The absence of active loans could not be verified.');
});
