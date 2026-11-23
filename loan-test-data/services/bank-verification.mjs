import { randomUUID } from 'node:crypto';

import { millisecondsPerDay, sandboxInstitutionProviderId as institutionProviderId, source } from '../constants.mjs';
import { poll, required, verify } from '../catalog-support.mjs';

const endpoints = {
  bankStatus: '/status',
  initiateLink: '/v1/linking/initiate',
  injectTransaction: '/transaction/inject',
  plaidLoginSuccess: '/linking/plaid/login-success',
  sandboxPublicToken: '/plaid/publicToken/get',
};

export async function initiateBankLink(state, { call }) {
  state.bvMainSession = randomUUID();
  state.bvSubSession = randomUUID();
  await call('bv', 'POST', endpoints.initiateLink, {
    body: {
      userId: state.userId, source, institutionProviderIds: [institutionProviderId],
      bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession,
    },
  });
}

export async function requestSandboxBankToken(state, { call }) {
  const result = await call('bv', 'POST', endpoints.sandboxPublicToken, {
    body: { clientId: state.clientId, institutionProviderId, source },
  });
  state.bankToken = required(result?.publicToken, 'sandbox bank token');
  verify(state.bankToken.startsWith('public-sandbox-'), 'The bank token is not from the sandbox.');
}

export async function linkAchBank(state, { call }) {
  const result = await call('bv', 'POST', endpoints.plaidLoginSuccess, {
    body: {
      userId: state.userId, publicToken: state.bankToken, source, institutionProviderId,
      bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession, isParallelLinking: false,
    },
  });
  state.bankId = required(result?.bankId, 'linked bank ID');
}

export async function waitForLinkedBank(state, { call, signal, pause }) {
  await poll(async (pollSignal) => {
    const result = await call('bv', 'GET', endpoints.bankStatus, {
      query: { userId: state.userId, source, bankId: state.bankId },
      signal: pollSignal,
    });
    return result?.banks?.some((bank) => bank.id === state.bankId && bank.status === 'COMPLETE');
  }, { signal, pause, attempts: 15, interval: 2000, message: 'The linked bank did not reach COMPLETE.' });
}

export async function injectPaycheck(state, { call }) {
  await call('bv', 'POST', endpoints.injectTransaction, {
    body: {
      clientId: state.clientId, source: 'qa', bankId: state.bankId, accountId: state.bankAccountId,
      transactions: [{
        amount: 508.49, simpleDescription: 'Direct Deposit ME MCCANDLESS LL Payroll',
        description: 'Direct Deposit ME MCCANDLESS LL Payroll', category: ['Food and Drink', 'Restaurants'],
        merchantCode: 'DDMMLLP', date: new Date(Date.now() - 5 * millisecondsPerDay).toISOString().replace(/\.\d{3}Z$/, 'Z'),
      }],
    },
  });
}
