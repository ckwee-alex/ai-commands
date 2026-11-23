import { required, verify } from '../catalog-support.mjs';

const endpoints = {
  clientId: (userId) => `/api/users/${encodeURIComponent(userId)}/client-id`,
  updatePhone: (userId) => `/api/users/${encodeURIComponent(userId)}/initiate-phone-number-update`,
  updateVerifiedAddress: (userId) => `/api/users/${encodeURIComponent(userId)}/update-verified-address`,
};

export async function readClientId(state, { call }) {
  const result = await call('user', 'GET', endpoints.clientId(state.userId));
  state.clientId = required(result?.clientId, 'client ID');
}

export async function verifyQaPhone(state, { call, fixtures }) {
  const result = await call('user', 'POST', endpoints.updatePhone(state.userId), {
    body: {
      phoneNumber: fixtures.phone,
      mfaVerification: { mfaId: state.mfaId, mfaVerificationCode: fixtures.verificationCode, returnContact: true },
    },
  });
  verify(result?.code === '1', 'The staging phone number was not saved.');
}

export async function setTexasAddress(state, { call }) {
  const result = await call('user', 'POST', endpoints.updateVerifiedAddress(state.userId), {
    body: {
      addressLine1: '100 Colorado St', addressLine2: 'Casa Grande', postalCode: '79602',
      city: 'Abilene', state: 'TX', country: 'US', agentEmail: state.email,
    },
  });
  verify(result?.status === 'PASSED' && result.code === '1', 'The verified address did not change to Texas.');
}
