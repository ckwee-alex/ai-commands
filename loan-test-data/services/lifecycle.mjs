import { randomUUID } from 'node:crypto';

import { appVersion, investmentProduct } from '../constants.mjs';
import { operation, verify } from '../catalog-support.mjs';
import { signCoreIdvDocuments } from './subscription.mjs';

const endpoints = {
  onboardState: '/onboard/state',
  retrievePii: (userId) => `/retrieve/pii/${encodeURIComponent(userId)}`,
  updateAddress: '/update/address',
  verifyIdv: '/verify/v6/idv',
};

const coreOnboardAddress = {
  addressLine1: '200 Brannan St', addressLine2: 'Apt 210', city: 'San Francisco',
  state: 'CA', postalCode: '94107', countryIsoCode: 'US', countryCode: '1', countryName: 'United States',
};
const maxIdvAgreementRetries = 3;

export const checkInitialPii = operation('check-initial-pii', 'set-birth-date', async (state, call) => {
  const result = await retrievePii(state, call);
  verify(result.address === null && result.phoneNumber === null,
    'The new account already has an address or phone number.');
});

export const setCoreAddress = operation('set-core-address', 'check-initial-pii', async (state, call) => {
  const result = await call('lifecycle', 'POST', endpoints.updateAddress, {
    body: {
      userId: state.userId, source: 'mobileapi', requestId: randomUUID(), coreOnboardAddress,
    },
  });
  verify(result?.status === 'UPDATE_SUCCESS', 'Core onboarding did not accept the staging address.');
});

export const verifyCorePii = operation('verify-core-pii', 'verify-qa-phone', async (state, call, fixtures) => {
  const result = await retrievePii(state, call);
  const addressMatches = Object.entries(coreOnboardAddress).every(([name, value]) => result.address?.[name] === value);
  verify(addressMatches && result.phoneNumber === fixtures.phone,
    'Core onboarding did not confirm the staging address and phone number.');
});

export const completeCoreOnboarding = operation('complete-core-onboarding', 'check-test-ssn', async (state, call, fixtures, signal, pause) => {
  const verifyIdv = () => call('lifecycle', 'POST', endpoints.verifyIdv, {
    body: { userId: state.userId, source: 'mobileapi', appVersion, ssn: state.ssn },
  });
  let result = await verifyIdv();
  for (let retry = 0; retry < maxIdvAgreementRetries && result?.status === 'ERR_IDV_AGREEMENTS_NOT_SIGNED'; retry++) {
    await signCoreIdvDocuments(state.userId, call);
    result = await verifyIdv();
  }
  verify(result?.status !== 'ERR_IDV_AGREEMENTS_NOT_SIGNED', 'Core IDV agreements are still unsigned after three retries.');
  verify(result?.status === 'ONBOARD_SUCCESS' && result.idvStatus === 'PASSED' &&
    result.kbaPending === false, 'Core onboarding did not pass verification.');
  delete state.ssn;
  await pause(5000, undefined, { signal });
});

export const checkInvestmentOnboarding = operation('check-investment-onboarding', 'set-test-income', async (state, call) => {
  const result = await call('lifecycle', 'POST', endpoints.onboardState, {
    body: { userId: state.userId, source: 'mobileapi', appVersion, productName: investmentProduct },
  });
  verify(result?.status === 'STATE_SUCCESS' && result.eligible === true &&
    result.stateName === 'NEW_ONBOARDING', 'Investment onboarding is unavailable for this account.');
});

async function retrievePii(state, call) {
  const result = await call('lifecycle', 'GET', endpoints.retrievePii(state.userId));
  verify(result?.status === 'GET_SUCCESS' && result.message === 'Success',
    'Core onboarding could not read the staging address and phone number.');
  return result;
}
