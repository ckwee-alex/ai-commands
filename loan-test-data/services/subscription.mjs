import { appVersion, investmentAgreement, investmentProduct } from '../constants.mjs';
import { operation, required, verify } from '../catalog-support.mjs';

const endpoints = {
  createAndSignCoreEsign: '/onboard/subscription/createSignEsign',
  idvEsign: '/v2/onboard/esign/',
  investmentEsign: '/v1/onboard/esign/',
  membershipStatus: '/subscription/v2/status',
  signEsign: '/v1/onboard/esign/sign',
};

export const signCoreDocuments = operation('sign-core-documents', 'read-client-id', async (state, call) => {
  const result = await call('subscription', 'POST', endpoints.createAndSignCoreEsign, {
    body: { userId: state.userId, source: 'mobileapi', signerIPAddr: '172.168.1.1' },
  });
  verify(result?.status === 'SUCCESS', 'Core documents were not signed.');
});

export const createInvestmentDocuments = operation('create-investment-documents', 'verify-risk-score', async (state, call) => {
  const result = await call('subscription', 'POST', endpoints.investmentEsign, {
    body: { userId: state.userId, source: 'mobileapi', productName: investmentProduct, semVerString: '7.96.0' },
  });
  const agreement = result?.subscriptionEsignDocuments?.find((doc) => doc.documentName === investmentAgreement);
  verify(result?.statusMessage === 'OK' && agreement?.esigned === false, 'The unsigned investment agreement is missing.');
  state.investmentDocumentId = required(agreement.documentId, 'investment agreement ID');
});

export const signInvestmentDocuments = operation('sign-investment-documents', 'create-investment-documents', async (state, call) => {
  const result = await signOnboardingDocuments(state.userId, call, [state.investmentDocumentId]);
  verify(result?.statusMessage === 'OK', 'The investment agreement could not be signed.');
});

export const confirmMembership = operation('confirm-membership', 'activate-membership', membership);

export const verifyFinalMembership = operation('verified', 'verify-no-active-loans', membership);

export async function signCoreIdvDocuments(userId, call) {
  const result = await call('subscription', 'POST', endpoints.idvEsign, {
    body: { userId, source: 'mobileapi', productName: 'ML-Lite' },
  });
  const documents = result?.mandatoryEsignDocuments;
  verify(Array.isArray(documents) && documents.length > 0, 'No mandatory Core IDV agreements were returned.');
  const documentIds = documents
    .filter((document) => document.esigned !== true)
    .map((document) => required(document.documentId, 'Core IDV agreement ID'));
  if (documentIds.length === 0) return;
  const signed = await signOnboardingDocuments(userId, call, documentIds);
  verify(signed?.statusMessage === 'OK', 'The Core IDV agreements could not be signed.');
}

function signOnboardingDocuments(userId, call, documentIds) {
  return call('subscription', 'POST', endpoints.signEsign, {
    body: { userId, signature: 'John Smith', source: 'mobileapi', signerIPAddr: '172.30.2.33', documentIds },
  });
}

async function membership(state, call, fixtures, signal, pause) {
  for (let attempt = 0; attempt < 5; attempt++) {
    const result = await call('subscription', 'GET', endpoints.membershipStatus, {
      query: { userId: state.userId, source: 'mobileapi', appVersion },
    });
    if (result?.statusCode === 0 && result.subscriptionStatus === 'active' &&
        result.subscriptionType === 'CB-Plus') return;
    if (attempt < 4) await pause(2000, undefined, { signal });
  }
  verify(false, 'An active CB+ membership was not confirmed.');
}
