import { required } from '../catalog-support.mjs';

const endpoints = {
  challenge: '/mfa/',
  qaPhoneSession: '/mfa/session/bypassNotificationOptions',
};

export async function startQaPhoneSession(state, { call, fixtures }) {
  const result = await call('mfa', 'POST', endpoints.qaPhoneSession, {
    body: {
      userId: state.userId, deliveryTarget: fixtures.phone, eventType: 'UPDATE_PHONENUMBER',
      tokenRequestAttempts: null, duration: null, recommendationId: null,
    },
  });
  state.mfaSessionId = required(result?.mfaSessionId, 'QA phone session ID');
}

export async function requestQaPhoneChallenge(state, { call, signal, pause }) {
  const result = await call('mfa', 'POST', endpoints.challenge, {
    headers: { 'x-source': 'mobileapp' },
    body: { mfaSessionId: state.mfaSessionId, duration: 1000000, attempts: null, requestId: null },
  });
  state.mfaId = required(result?.mfaId, 'QA phone challenge ID');
  await pause(500, undefined, { signal });
}
