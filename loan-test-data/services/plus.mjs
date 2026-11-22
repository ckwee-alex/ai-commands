import { investmentAgreement } from '../constants.mjs';
import { operation, verify } from '../catalog-support.mjs';
import { verifySignedDocuments } from './investment.mjs';

const endpoints = {
  accountDetails: (userId) => `/v1/accounts/${encodeURIComponent(userId)}`,
  accountEsign: (userId) => `/v1/account/esign/${encodeURIComponent(userId)}`,
  createInvestmentAccount: '/v1/accounts/investment',
  riskAnswers: '/v2/risk/answers',
  riskQuestions: '/v2/risk/questions',
  riskScore: '/v2/risk/score',
};

export const readRiskQuestions = operation('read-risk-questions', 'check-investment-onboarding', async (state, call) => {
  await call('plus', 'GET', endpoints.riskQuestions, { query: { accountType: 'INVESTMENT' } });
});

export const submitRiskAnswers = operation('submit-risk-answers', 'read-risk-questions', async (state, call) => {
  await call('plus', 'PUT', endpoints.riskAnswers, {
    body: {
      userId: state.userId,
      answers: {
        timeHorizon: '5c1be9663857e5c1b7f2b19d', riskQ1: '5c1be9663857e5c1b7f2b1a3',
        riskQ2: '5c1be9663857e5c1b7f2b1a9', riskQ3: '5c1be9663857e5c1b7f2b1ad',
        employerIsBroker: 'false', politicallyExposed: 'false',
      },
    },
  });
});

export const verifyRiskScore = operation('verify-risk-score', 'submit-risk-answers', async (state, call) => {
  const result = await call('plus', 'GET', endpoints.riskScore, { query: { userId: state.userId } });
  verify(result?.exception === null && result.riskTolerance === 'MODERATE' &&
    result.score >= 0.45 && result.score <= 0.61,
    'The investment risk score did not match the fixture.');
});

export const verifyInvestmentDocuments = operation('verify-investment-documents', 'sign-investment-documents', async (state, call) => {
  const result = await call('plus', 'GET', endpoints.accountEsign(state.userId), { query: { source: 'karateTest' } });
  verify(result?.subscriptionEsignDocuments?.some((doc) =>
    doc.documentName === investmentAgreement && doc.esigned === true), 'The signed investment agreement is missing.');
  await verifySignedDocuments(state, call);
});

export const createInvestmentAccount = operation('create-investment-account', 'verify-investment-documents', async (state, call) => {
  const result = await call('plus', 'POST', endpoints.createInvestmentAccount, { body: { userId: state.userId } });
  verify(result?.status === 'PLUS_API_SUCCESS' && result.exception == null,
    'Investment account creation failed.');
});

export const verifyInvestmentAccount = operation('verify-investment-account', 'create-investment-account', async (state, call) => {
  const result = await call('plus', 'GET', endpoints.accountDetails(state.userId), {
    query: { showClosedAccounts: false, realTimeBalance: true },
  });
  verify(result?.status === 'PLUS_API_SUCCESS' && result.exception == null &&
    result.accounts?.some((account) => account.accountInternalType === 'INVESTMENT' && account.accountStatus === 'OPEN'),
  'Investment account verification failed.');
});
