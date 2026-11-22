import { operation, required, verify } from '../catalog-support.mjs';

const endpoints = {
  byUserId: '/info/getByUserId',
};

export const readCheckingAccount = operation('read-checking-account', 'wait-for-linked-bank', async (state, call) => {
  const result = await call('bankInfo', 'POST', endpoints.byUserId, {
    body: { userId: state.userId, level: ['bank'], models: ['lasic2'], options: { bankStatus: ['COMPLETE'] } },
  });
  const bank = result?.banks?.find((candidate) => candidate.bankName === state.bankName);
  verify(bank?.bvBankId === state.bankId, 'Bank enrichment returned a different bank.');
  const checking = bank.accounts?.find((account) => account.subType === 'CHECKING');
  state.bankAccountId = required(checking?.bvAccountId, 'checking account ID');
});
