import { randomUUID } from 'node:crypto';

import { millisecondsPerDay, source } from '../constants.mjs';
import { operation, required, verify } from '../catalog-support.mjs';

const endpoints = {
  bankStatus: '/status',
  initiateLink: '/linking/initiate',
  injectTransaction: '/transaction/inject',
  plaidLoginSuccess: '/linking/plaid/login-success',
  sandboxPublicToken: '/plaid/publicToken/get',
};

const institutionProviderId = 8822;

export const initiateBankLink = operation('initiate-bank-link', 'complete-core-onboarding', async (state, call) => {
  state.bvMainSession = randomUUID();
  state.bvSubSession = randomUUID();
  await call('bv', 'GET', endpoints.initiateLink, {
    query: {
      userId: state.userId, source, institutionProviderId,
      bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession,
    },
  });
});

export const requestSandboxBankToken = operation('request-sandbox-bank-token', 'initiate-bank-link', async (state, call) => {
  const result = await call('bv', 'POST', endpoints.sandboxPublicToken, {
    body: { clientId: state.clientId, institutionProviderId, source },
  });
  state.bankToken = required(result?.publicToken, 'sandbox bank token');
  verify(state.bankToken.startsWith('public-sandbox-'), 'The bank token is not from the sandbox.');
});

export const linkAchBank = operation('link-ach-bank', 'request-sandbox-bank-token', async (state, call) => {
  const result = await call('bv', 'POST', endpoints.plaidLoginSuccess, {
    body: {
      userId: state.userId, publicToken: state.bankToken, source, institutionProviderId,
      bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession, isParallelLinking: false,
    },
  });
  state.bankId = required(result?.bankId, 'linked bank ID');
});

export const waitForLinkedBank = operation('wait-for-linked-bank', 'link-ach-bank', async (state, call, fixtures, signal, pause) => {
  for (let attempt = 0; attempt < 40; attempt++) {
    const result = await call('bv', 'GET', endpoints.bankStatus, {
      query: { userId: state.userId, source, bankId: state.bankId },
    });
    const bank = result?.banks?.find((candidate) => candidate.id === state.bankId);
    if (bank?.status === 'COMPLETE') {
      state.bankName = required(bank.institutionName, 'linked bank name');
      return;
    }
    if (attempt < 39) await pause(3000, undefined, { signal });
  }
  verify(false, 'The linked bank did not reach COMPLETE.');
});

export const injectPaycheck = operation('inject-paycheck', 'read-checking-account', async (state, call) => {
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
});
