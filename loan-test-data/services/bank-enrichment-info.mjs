import { required } from '../catalog-support.mjs';

const endpoints = {
  byUserId: '/info/getByUserId',
};

export async function readCheckingAccount(state, { call }) {
  const result = await call('bankInfo', 'POST', endpoints.byUserId, {
    body: { userId: state.userId, level: ['bank', 'account'], models: ['lasic2'], options: { bankStatus: ['COMPLETE'] } },
  });
  const bank = result?.banks?.find((candidate) => candidate.bvBankId === state.bankId);
  const checking = bank?.accounts?.find((account) => account.subType === 'CHECKING');
  state.bankAccountId = required(checking?.bvAccountId, 'checking account ID');
}
