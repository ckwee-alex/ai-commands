import { required, verify } from '../catalog-support.mjs';
import { appVersion, source } from '../constants.mjs';

const endpoints = {
  firstCbplusFeeDate: '/onboard/cbp/first-fee-date',
  onboardingEsign: '/v2/onboard/esign',
  signEsign: '/v1/onboard/esign/sign',
  subscribeCbplus: '/onboard/cbp/subscribe/v3',
};
const investmentProduct = 'INVESTMENTPROFILE';
const investmentAgreement = 'Investment Advisory Agreement';
const signerIPAddr = '172.30.2.33';
const weeklySchedule = { payFrequency: 'Weekly', payFrequencyType: 'sameDayOfWeek' };
const newYorkDate = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
});

export async function createInvestmentDocuments(state, { call }) {
  const result = await call('subscription', 'POST', endpoints.onboardingEsign, {
    body: { userId: state.userId, source: 'mobileapi', productName: investmentProduct },
  });
  const agreement = result?.mandatoryEsignDocuments?.find((doc) => doc.documentName === investmentAgreement);
  verify(result?.statusMessage === 'OK', 'The investment agreement could not be created.');
  state.investmentDocumentId = required(agreement?.documentId, 'investment agreement ID');
}

export async function signInvestmentDocuments(state, { call }) {
  const result = await signOnboardingDocuments(state.userId, call, [state.investmentDocumentId]);
  verify(result?.statusMessage === 'OK', 'The investment agreement could not be signed.');
}

export async function signCoreIdvDocuments(userId, call) {
  const result = await call('subscription', 'POST', endpoints.onboardingEsign, {
    body: { userId, source: 'lifecycleapi', productName: 'IDV' },
  });
  const documents = result?.mandatoryEsignDocuments;
  verify(result?.statusMessage === 'OK' && Array.isArray(documents), 'Core IDV agreements could not be loaded.');
  const documentIds = documents
    .filter((document) => document.esigned !== true)
    .map((document) => required(document.documentId, 'Core IDV agreement ID'));
  if (documentIds.length === 0) return;
  const signed = await signOnboardingDocuments(userId, call, documentIds);
  verify(signed?.statusMessage === 'OK', 'The Core IDV agreements could not be signed.');
}

export async function readFirstCbplusFeeDate(state, { call }) {
  const payDate1 = newYorkDate.format(new Date());
  const result = await call('subscription', 'GET', endpoints.firstCbplusFeeDate, {
    query: { userId: state.userId, source, ...weeklySchedule, payDate1 },
  });
  state.cbplusSchedule = {
    ...weeklySchedule, payDate1: payDate1 + 'T12:00:00.000Z',
    firstFeeDate: required(result?.firstFeeDate, 'first CB+ fee date'),
  };
}

export async function subscribeStandaloneCbplus(state, { call }) {
  const result = await call('subscription', 'POST', endpoints.subscribeCbplus, {
    body: {
      userId: state.userId, source, appVersion, fundId: state.walletFundId,
      signerIPAddr, ...state.cbplusSchedule, entryPoint: 'STANDALONE',
    },
  });
  verify(result?.status === 'SUCCESS', 'Subscription API did not confirm CB+ enrollment.');
}

function signOnboardingDocuments(userId, call, documentIds) {
  return call('subscription', 'POST', endpoints.signEsign, {
    body: { userId, signature: 'John Smith', source: 'mobileapi', signerIPAddr, documentIds },
  });
}
