import { randomInt, randomUUID } from 'node:crypto';

import { appVersion } from '../constants.mjs';
import { verify } from '../catalog-support.mjs';
import { signCoreIdvDocuments } from './subscription.mjs';

const endpoints = {
  onboardState: '/onboard/state',
  updateAddress: '/update/address',
  verifyIdv: '/verify/v6/idv',
};

const coreOnboardAddress = {
  addressLine1: '200 Brannan St', addressLine2: 'Apt 210', city: 'San Francisco',
  state: 'CA', postalCode: '94107', countryIsoCode: 'US', countryCode: '1', countryName: 'United States',
};

export async function setCoreAddress(state, { call }) {
  const result = await call('lifecycle', 'POST', endpoints.updateAddress, {
    body: {
      userId: state.userId, source: 'mobileapi', requestId: randomUUID(), coreOnboardAddress,
    },
  });
  verify(result?.status === 'UPDATE_SUCCESS', 'Core onboarding did not accept the staging address.');
}

export async function completeCoreOnboarding(state, { call }) {
  const ssn = generateTestSsn();
  const verifyIdv = () => call('lifecycle', 'POST', endpoints.verifyIdv, {
    body: { userId: state.userId, source: 'mobileapi', appVersion, ssn },
  });
  let result = await verifyIdv();
  if (result?.status === 'ERR_IDV_AGREEMENTS_NOT_SIGNED') {
    await signCoreIdvDocuments(state.userId, call);
    result = await verifyIdv();
  }
  verify(result?.status === 'ONBOARD_SUCCESS' && result.idvStatus === 'PASSED' &&
    result.kbaPending === false, 'Core onboarding did not pass verification.');
}

export async function verifyCoreOnboarding(state, { call }) {
  const result = await call('lifecycle', 'POST', endpoints.onboardState, {
    body: { userId: state.userId, source: 'mobileapi', appVersion, productName: 'IDV' },
  });
  verify(result?.status === 'STATE_SUCCESS' && result.stateName === 'ONBOARDED',
    'Lifecycle did not confirm Core onboarding.');
}

function generateTestSsn() {
  const areaIndex = randomInt(1, 899);
  const area = areaIndex >= 666 ? areaIndex + 1 : areaIndex;
  return String(area).padStart(3, '0') +
    String(randomInt(1, 100)).padStart(2, '0') + String(randomInt(1, 10000)).padStart(4, '0');
}
