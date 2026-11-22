import { randomInt } from 'node:crypto';

import { dateOfBirth } from '../constants.mjs';
import { operation, required, verify } from '../catalog-support.mjs';

const endpoints = {
  checkSsnEligibility: (userId) => `/api/users/${encodeURIComponent(userId)}/check-ssn-update-eligibility`,
  clientId: (userId) => `/api/users/${encodeURIComponent(userId)}/client-id`,
  updateBirthDate: (userId) => `/api/users/${encodeURIComponent(userId)}/update-date-of-birth`,
  updatePhone: (userId) => `/api/users/${encodeURIComponent(userId)}/initiate-phone-number-update`,
  updateVerifiedAddress: (userId) => `/api/users/${encodeURIComponent(userId)}/update-verified-address`,
};

export const readClientId = operation('read-client-id', 'create-account', async (state, call) => {
  const result = await call('user', 'GET', endpoints.clientId(state.userId));
  state.clientId = required(result?.clientId, 'client ID');
});

export const setBirthDate = operation('set-birth-date', 'sign-core-documents', async (state, call) => {
  const result = await call('user', 'PUT', endpoints.updateBirthDate(state.userId), {
    headers: { 'x-source': 'qds' }, body: { dateOfBirth },
  });
  verify(result?.code === '1', 'The date of birth update failed.');
});

export const verifyQaPhone = operation('verify-qa-phone', 'request-qa-phone-challenge', async (state, call, fixtures, signal, pause) => {
  const result = await call('user', 'POST', endpoints.updatePhone(state.userId), {
    body: {
      phoneNumber: fixtures.phone,
      mfaVerification: { mfaId: state.mfaId, mfaVerificationCode: fixtures.verificationCode, returnContact: true },
    },
  });
  verify(result?.status === 'PASSED', 'The staging phone update did not pass verification.');
  await pause(7000, undefined, { signal });
});

export const checkTestSsn = operation('check-test-ssn', 'verify-core-pii', async (state, call) => {
  const areaIndex = randomInt(1, 899);
  const area = areaIndex >= 666 ? areaIndex + 1 : areaIndex;
  const ssn = String(area).padStart(3, '0') +
    String(randomInt(1, 100)).padStart(2, '0') + String(randomInt(1, 10000)).padStart(4, '0');
  const result = await call('user', 'POST', endpoints.checkSsnEligibility(state.userId), {
    headers: { 'x-source': 'mobileapi' }, body: { ssn },
  });
  verify(result?.status === 'PASSED' && result.code === '1', 'The staging identity value is not available.');
  state.ssn = ssn;
});

export const setTexasAddress = {
  ...operation('set-texas-address', 'verify-investment-account', async (state, call) => {
    const result = await call('user', 'POST', endpoints.updateVerifiedAddress(state.userId), {
      body: {
        addressLine1: '100 Colorado St', addressLine2: 'Casa Grande', postalCode: '79602',
        city: 'Abilene', state: 'TX', country: 'US', agentEmail: state.email,
      },
    });
    verify(result?.status === 'PASSED' && result.code === '1', 'The verified address did not change to Texas.');
  }, 'texas'),
  provides: 'address-ready',
};
