import { operation } from './catalog-support.mjs';
import { authorizeSignup, createAccount } from './services/auth.mjs';
import { enrichBank, setTestIncome } from './services/bank-enrichment.mjs';
import { readCheckingAccount } from './services/bank-enrichment-info.mjs';
import {
  initiateBankLink,
  requestSandboxBankToken,
  linkAchBank,
  waitForLinkedBank,
  injectPaycheck,
} from './services/bank-verification.mjs';
import {
  checkCureRoute,
  gradeLoan,
  startApplication,
  activateMembership,
  withdrawApplication,
  verifyWithdrawal,
} from './services/cbplus.mjs';
import {
  checkInitialPii,
  setCoreAddress,
  verifyCorePii,
  completeCoreOnboarding,
  checkInvestmentOnboarding,
} from './services/lifecycle.mjs';
import { verifyNoActiveLoans } from './services/loan.mjs';
import { startQaPhoneSession, requestQaPhoneChallenge } from './services/mfa.mjs';
import {
  readRiskQuestions,
  submitRiskAnswers,
  verifyRiskScore,
  verifyInvestmentDocuments,
  createInvestmentAccount,
  verifyInvestmentAccount,
} from './services/plus.mjs';
import {
  signCoreDocuments,
  createInvestmentDocuments,
  signInvestmentDocuments,
  confirmMembership,
  verifyFinalMembership,
} from './services/subscription.mjs';
import {
  readClientId,
  setBirthDate,
  verifyQaPhone,
  checkTestSsn,
  setTexasAddress,
} from './services/user.mjs';

const keepStandardAddress = {
  ...operation('keep-standard-address', 'verify-investment-account', async () => {}, 'standard'),
  provides: 'address-ready',
};

export const catalog = [
  authorizeSignup,
  createAccount,
  readClientId,
  signCoreDocuments,
  setBirthDate,
  checkInitialPii,
  setCoreAddress,
  startQaPhoneSession,
  requestQaPhoneChallenge,
  verifyQaPhone,
  verifyCorePii,
  checkTestSsn,
  completeCoreOnboarding,
  initiateBankLink,
  requestSandboxBankToken,
  linkAchBank,
  waitForLinkedBank,
  readCheckingAccount,
  injectPaycheck,
  enrichBank,
  setTestIncome,
  checkInvestmentOnboarding,
  readRiskQuestions,
  submitRiskAnswers,
  verifyRiskScore,
  createInvestmentDocuments,
  signInvestmentDocuments,
  verifyInvestmentDocuments,
  createInvestmentAccount,
  verifyInvestmentAccount,
  keepStandardAddress,
  setTexasAddress,
  checkCureRoute,
  gradeLoan,
  startApplication,
  activateMembership,
  confirmMembership,
  withdrawApplication,
  verifyWithdrawal,
  verifyNoActiveLoans,
  verifyFinalMembership,
];
