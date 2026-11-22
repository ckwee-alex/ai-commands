import { operation } from './catalog-support.mjs';

import * as auth from './services/auth.mjs';
import * as bankEnrichmentInfo from './services/bank-enrichment-info.mjs';
import * as bankEnrichment from './services/bank-enrichment.mjs';
import * as bankVerification from './services/bank-verification.mjs';
import * as cbplus from './services/cbplus.mjs';
import * as lifecycle from './services/lifecycle.mjs';
import * as loan from './services/loan.mjs';
import * as mfa from './services/mfa.mjs';
import * as plus from './services/plus.mjs';
import * as subscription from './services/subscription.mjs';
import * as user from './services/user.mjs';

export const catalog = [
  operation('authorize-signup', null, auth.authorizeSignup),
  operation('create-account', 'authorize-signup', auth.createAccount),
  operation('read-client-id', 'create-account', user.readClientId),
  operation('sign-core-documents', 'read-client-id', subscription.signCoreDocuments),
  operation('set-birth-date', 'sign-core-documents', user.setBirthDate),
  operation('check-initial-pii', 'set-birth-date', lifecycle.checkInitialPii),
  operation('set-core-address', 'check-initial-pii', lifecycle.setCoreAddress),
  operation('start-qa-phone-session', 'set-core-address', mfa.startQaPhoneSession),
  operation('request-qa-phone-challenge', 'start-qa-phone-session', mfa.requestQaPhoneChallenge),
  operation('verify-qa-phone', 'request-qa-phone-challenge', user.verifyQaPhone),
  operation('verify-core-pii', 'verify-qa-phone', lifecycle.verifyCorePii),
  operation('check-test-ssn', 'verify-core-pii', user.checkTestSsn),
  operation('complete-core-onboarding', 'check-test-ssn', lifecycle.completeCoreOnboarding),

  operation('initiate-bank-link', 'complete-core-onboarding', bankVerification.initiateBankLink),
  operation('request-sandbox-bank-token', 'initiate-bank-link', bankVerification.requestSandboxBankToken),
  operation('link-ach-bank', 'request-sandbox-bank-token', bankVerification.linkAchBank),
  operation('wait-for-linked-bank', 'link-ach-bank', bankVerification.waitForLinkedBank),
  operation('read-checking-account', 'wait-for-linked-bank', bankEnrichmentInfo.readCheckingAccount),
  operation('inject-paycheck', 'read-checking-account', bankVerification.injectPaycheck),
  operation('enrich-bank', 'inject-paycheck', bankEnrichment.enrichBank),
  operation('set-test-income', 'enrich-bank', bankEnrichment.setTestIncome),

  operation('check-investment-onboarding', 'set-test-income', lifecycle.checkInvestmentOnboarding),
  operation('read-risk-questions', 'check-investment-onboarding', plus.readRiskQuestions),
  operation('submit-risk-answers', 'read-risk-questions', plus.submitRiskAnswers),
  operation('verify-risk-score', 'submit-risk-answers', plus.verifyRiskScore),
  operation('create-investment-documents', 'verify-risk-score', subscription.createInvestmentDocuments),
  operation('sign-investment-documents', 'create-investment-documents', subscription.signInvestmentDocuments),
  operation('verify-investment-documents', 'sign-investment-documents', plus.verifyInvestmentDocuments),
  operation('create-investment-account', 'verify-investment-documents', plus.createInvestmentAccount),
  operation('verify-investment-account', 'create-investment-account', plus.verifyInvestmentAccount),

  operation('keep-standard-address', 'verify-investment-account', async () => {}, {
    address: 'standard', provides: 'address-ready',
  }),
  operation('set-texas-address', 'verify-investment-account', user.setTexasAddress, {
    address: 'texas', provides: 'address-ready',
  }),

  operation('check-cure-route', 'address-ready', cbplus.checkCureRoute),
  operation('grade-loan', 'check-cure-route', cbplus.gradeLoan),
  operation('start-application', 'grade-loan', cbplus.startApplication),
  operation('activate-membership', 'start-application', cbplus.activateMembership),
  operation('confirm-membership', 'activate-membership', subscription.confirmMembership),

  operation('withdraw-application', 'confirm-membership', cbplus.withdrawApplication),
  operation('verify-withdrawal', 'withdraw-application', cbplus.verifyWithdrawal),
  operation('verify-no-active-loans', 'verify-withdrawal', loan.verifyNoActiveLoans),
  operation('verified', 'verify-no-active-loans', subscription.confirmMembership),
];
