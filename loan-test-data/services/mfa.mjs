import { operation, required } from '../catalog-support.mjs';

const endpoints = {
  challenge: '/mfa/',
  qaPhoneSession: '/mfa/session/bypassNotificationOptions',
};

export const startQaPhoneSession = operation('start-qa-phone-session', 'set-core-address', async (state, call, fixtures) => {
  const result = await call('mfa', 'POST', endpoints.qaPhoneSession, {
    body: {
      userId: state.userId, deliveryTarget: fixtures.phone, eventType: 'UPDATE_PHONENUMBER',
      tokenRequestAttempts: null, duration: null, recommendationId: null,
    },
  });
  state.mfaSessionId = required(result?.mfaSessionId, 'QA phone session ID');
});

export const requestQaPhoneChallenge = operation('request-qa-phone-challenge', 'start-qa-phone-session', async (state, call, fixtures, signal, pause) => {
  const result = await call('mfa', 'POST', endpoints.challenge, {
    headers: { 'x-source': 'mobileapp' },
    body: { mfaSessionId: state.mfaSessionId, duration: 1000000, attempts: null, requestId: null },
  });
  state.mfaId = required(result?.mfaId, 'QA phone challenge ID');
  await pause(500, undefined, { signal });
});
