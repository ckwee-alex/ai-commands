import { millisecondsPerDay } from '../constants.mjs';

const endpoints = {
  enrich: '/enrich',
  mockPcd5: '/user/pcd5/mock',
};

export async function enrichBank(state, { call }) {
  await call('bve', 'POST', endpoints.enrich, {
    body: { bankId: state.bankId, clientId: state.clientId, enrich: 1, service: 'Linking', userId: state.userId },
  });
}

export async function setTestIncome(state, { call }) {
  const date = (days) => new Date(Date.now() + days * millisecondsPerDay).toISOString().slice(0, 10);
  await call('bve', 'POST', endpoints.mockPcd5, {
    statuses: [204],
    body: {
      clientId: state.clientId,
      pcd5User: { pcd5SummaryList: [{
        accountType: 'externalaccount', bvAccountId: state.bankAccountId, dailyIncome: 10000,
        pcdIncome: 10000, lastPayCheckAmount: 10000, isTargetIncome: true,
        lastPayCheckDate: date(-20), nextPayCheckDate: date(7), nextPayCheckDate2: date(30),
        tagger: 'monthly', paycheckStatus: 'active',
      }] },
    },
  });
}
