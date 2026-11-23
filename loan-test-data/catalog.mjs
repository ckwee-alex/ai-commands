import { operation } from './catalog-support.mjs';

import * as auth from './services/auth.mjs';
import * as bankVerification from './services/bank-verification.mjs';
import * as lifecycle from './services/lifecycle.mjs';
import * as mfa from './services/mfa.mjs';
import * as subscriptionPlatform from './services/subscription-platform.mjs';
import * as subscription from './services/subscription.mjs';
import * as user from './services/user.mjs';
import * as wallet from './services/wallet.mjs';

const coreOperations = [
  ...signupOperations(auth.createCoreAccount),
  operation('set-core-address', 'create-account', lifecycle.setCoreAddress),
  operation('start-qa-phone-session', 'set-core-address', mfa.startQaPhoneSession),
  operation('request-qa-phone-challenge', 'start-qa-phone-session', mfa.requestQaPhoneChallenge),
  operation('verify-qa-phone', 'request-qa-phone-challenge', user.verifyQaPhone),
  operation('complete-core-onboarding', 'verify-qa-phone', lifecycle.completeCoreOnboarding),
  operation('verify-core-onboarding', 'complete-core-onboarding', lifecycle.verifyCoreOnboarding),
];

const cbplusMembershipOperations = [
  ...coreOperations,
  operation('read-client-id', 'verify-core-onboarding', user.readClientId),
  operation('initiate-bank-link', 'read-client-id', bankVerification.initiateBankLink),
  operation('request-sandbox-bank-token', 'initiate-bank-link', bankVerification.requestSandboxBankToken),
  operation('link-ach-bank', 'request-sandbox-bank-token', bankVerification.linkAchBank),
  operation('wait-for-linked-bank', 'link-ach-bank', bankVerification.waitForLinkedBank),
  operation('create-wallet-ach-agreement', 'wait-for-linked-bank', wallet.createAchAgreement),
  operation('add-wallet-ach-fund', 'create-wallet-ach-agreement', wallet.addAchFund),
  operation('read-first-cbplus-fee-date', 'add-wallet-ach-fund', subscription.readFirstCbplusFeeDate),
  operation('subscribe-standalone-cbplus', 'read-first-cbplus-fee-date', subscription.subscribeStandaloneCbplus),
  operation('verify-cbplus-membership', 'subscribe-standalone-cbplus', subscriptionPlatform.confirmMembership),
];

export const catalog = {
  lite: { operations: signupOperations(auth.createLiteAccount), terminalFact: 'create-account' },
  core: { operations: coreOperations, terminalFact: 'verify-core-onboarding' },
  'cbplus-membership': { operations: cbplusMembershipOperations, terminalFact: 'verify-cbplus-membership' },
};

function signupOperations(createAccount) {
  return [
    operation('authorize-signup', null, auth.authorizeSignup),
    operation('create-account', 'authorize-signup', createAccount),
  ];
}
