import { randomUUID } from 'node:crypto';

import { required } from '../catalog-support.mjs';

const endpoints = {
  authorize: '/api/authorize',
  signUp: '/api/sign-up',
};

const signupPassword = 'Moneylion1!';
const dateOfBirth = '02-28-1975';

export async function authorizeSignup(state, { call, fixtures }) {
  state.sessionId = randomUUID();
  await call('auth', 'POST', endpoints.authorize, {
    headers: { 'x-session-id': state.sessionId },
    body: {
      clientId: fixtures.authClientId, redirectUri: 'https://web.moneylion.dev/auth/callback',
      responseType: 'code', scope: 'profile', state: randomUUID(),
    },
  });
}

export async function createLiteAccount(state, { call, fixtures }) {
  await signUp(state, call, fixtures);
}

export async function createCoreAccount(state, { call, fixtures }) {
  await signUp(state, call, fixtures, { dob: dateOfBirth });
}

async function signUp(state, call, fixtures, extraFields = {}) {
  const email = 'lsrloan' + randomUUID().replaceAll('-', '') + '@' + fixtures.emailDomain;
  state.email = email;
  const result = await call('auth', 'POST', endpoints.signUp, {
    headers: {
      'x-client-id': fixtures.authClientId, 'x-device-id': 'karateApiTest',
      'x-session-id': state.sessionId, 'x-request-id': randomUUID(),
    },
    body: {
      email, password: signupPassword, confirmPassword: signupPassword, firstName: 'John', lastName: 'Smith',
      ...extraFields,
    },
  });
  state.userId = required(result?.userId, 'user ID');
}
