import { investmentProduct } from '../constants.mjs';
import { verify } from '../catalog-support.mjs';

const endpoints = {
  signedDocuments: (userId) => `/v1/esign/${encodeURIComponent(userId)}/signed`,
};

export async function verifySignedDocuments(state, call) {
  const signed = await call('investment', 'GET', endpoints.signedDocuments(state.userId), {
    headers: { 'x-moneylion-user-id': state.userId },
    query: { productName: investmentProduct, source: 'karateapi' },
  });
  const documents = signed?.payload?.subscriptionEsignDocuments;
  verify(signed?.payload?.statusMessage === 'OK' && documents?.length > 0 &&
    documents.every((doc) => doc.esigned === true),
  'Investment account management did not return signed documents.');
}
