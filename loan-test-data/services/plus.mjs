import { appVersion } from '../constants.mjs';
import { required, verify } from '../catalog-support.mjs';

const endpoints = {
  createInvestmentAccount: '/v2/account/investment',
  riskQuestionnaire: '/v3/risk/questionnaire',
};
const flow = 'SIMPLIFIED';
const fixtureAnswers = {
  timeHorizon: '3-5 years',
  riskQ1: 'I can handle some ups and downs for better growth.',
  riskQ2: 'I mostly want growth, with a little stability on the side.',
  riskQ3: 'Do nothing and stay invested.',
  employerIsBroker: false,
  politicallyExposed: false,
  irsNotified: false,
};

export async function readRiskQuestionnaire(state, { call }) {
  const result = await call('plus', 'GET', endpoints.riskQuestionnaire, {
    query: { userId: state.userId, flow },
  });
  const questionnaireId = required(result?.id, 'risk questionnaire ID');
  const answers = Object.fromEntries(Object.entries(fixtureAnswers).map(([key, answer]) => {
    const question = result.userRiskQuestions?.find((item) => item.key === key);
    const questionId = required(question?.id, key + ' question ID');
    const value = typeof answer === 'boolean' ? String(answer) :
      required(question.options?.find((option) => option.text === answer)?.id, key + ' answer ID');
    return [questionId, value];
  }));
  state.riskQuestionnaire = { questionnaireId, flow, answers };
}

export async function createInvestmentAccount(state, { call }) {
  const result = await call('plus', 'POST', endpoints.createInvestmentAccount, {
    headers: { 'x-source': 'mobileapi', 'x-app-version': appVersion },
    body: { userId: state.userId, ...state.riskQuestionnaire },
  });
  verify(result?.status === 'OK', 'Investment account creation failed.');
}
