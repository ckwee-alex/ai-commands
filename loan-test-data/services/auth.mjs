import { randomUUID } from 'node:crypto';

import { dateOfBirth } from '../constants.mjs';
import { operation, required } from '../catalog-support.mjs';

const endpoints = {
  authorize: '/api/authorize',
  signUp: '/api/sign-up',
};

const signupPassword = 'Moneylion1!';

export const authorizeSignup = operation('authorize-signup', null, async (state, call, fixtures) => {
  state.sessionId = randomUUID();
  await call('auth', 'POST', endpoints.authorize, {
    headers: { 'x-session-id': state.sessionId },
    body: {
      clientId: fixtures.authClientId, redirectUri: 'https://web.moneylion.dev/auth/callback',
      responseType: 'code', scope: 'profile', state: randomUUID(),
    },
  });
});

export const createAccount = operation('create-account', 'authorize-signup', async (state, call, fixtures) => {
  const email = 'lsrloan' + randomUUID().replaceAll('-', '') + '@' + fixtures.emailDomain;
  state.email = email;
  const result = await call('auth', 'POST', endpoints.signUp, {
    headers: {
      'x-client-id': fixtures.authClientId, 'x-device-id': 'karateApiTest',
      'x-session-id': state.sessionId, 'x-request-id': randomUUID(),
    },
    body: {
      email, password: signupPassword, confirmPassword: signupPassword, firstName: 'John', lastName: 'Smith',
      brand: 'ml', source: 'karateTest', deviceId: 'karateTest', userAgent: 'karateTest',
      requestId: randomUUID(), dob: dateOfBirth, employmentType: 'E', averageGrossMonthlyIncome: 3000,
    },
  });
  state.userId = required(result?.userId, 'user ID');
});
