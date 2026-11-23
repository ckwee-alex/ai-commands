import { randomUUID } from 'node:crypto';

import { required, verify } from '../catalog-support.mjs';
import { sandboxInstitutionProviderId } from '../constants.mjs';

const endpoints = {
  bankAccounts: '/v2/fund/bv-ach/accounts',
  generateEsign: '/fund/generate-esign-doc',
};

export async function createAchAgreement(state, { call }) {
  const result = await call('wallet', 'POST', endpoints.generateEsign, {
    headers: { 'Api-Version': '3' },
    body: { userId: state.userId, bankId: state.bankId, institutionId: sandboxInstitutionProviderId },
  });
  const checking = result?.funds?.find((fund) => fund.bankId === state.bankId && fund.accountType === 'C');
  const agreement = checking?.productAuthorizationEsign?.find((document) => document.product === 'WALLET');
  state.walletAccountId = required(checking?.accountId, 'Wallet checking account ID');
  state.walletAgreementId = required(agreement?.documentId, 'Wallet agreement ID');
}

export async function addAchFund(state, { call }) {
  const result = await call('wallet', 'POST', endpoints.bankAccounts, {
    headers: { 'x-request-id': randomUUID() },
    body: {
      userId: state.userId, bankId: state.bankId,
      accountIds: [state.walletAccountId], documentIds: [state.walletAgreementId],
    },
  });
  const fundId = result?.funds?.[0]?.id;
  verify(Number.isSafeInteger(fundId) && fundId > 0, 'Wallet did not return an ACH fund ID.');
  state.walletFundId = String(fundId);
}
