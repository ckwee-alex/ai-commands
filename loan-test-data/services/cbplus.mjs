import { appVersion, source } from '../constants.mjs';
import { operation, required, verify } from '../catalog-support.mjs';
import { OperationError } from '../workflow.mjs';

const endpoints = {
  ancillary: (applicationId) => `/application/${encodeURIComponent(applicationId)}/ancillary`,
  application: (userId) => `/application/${encodeURIComponent(userId)}`,
  cureRouteEligibility: (userId) => `/user/${encodeURIComponent(userId)}/cbplus/cure-route-eligibility`,
  eligibility: (userId) => `/user/${encodeURIComponent(userId)}/cbplus/eligibility`,
  latestApplicationStatus: (userId) => `/user/${encodeURIComponent(userId)}/latest-application-status`,
  withdrawApplication: (userId) => `/application/${encodeURIComponent(userId)}/withdraw-application`,
};

const flowCode = 'CBL06';

export const checkCureRoute = operation('check-cure-route', 'address-ready', async (state, call) => {
  const result = await call('cbplus', 'POST', endpoints.cureRouteEligibility(state.userId), {
    body: { appVersion, flowCode, entryPoint: source, testValues: {} },
  });
  verify(result?.body?.cureRouteResultStatus === 'ELIGIBLE_TO_PROCEED', 'The account cannot proceed to loan grading.');
});

export const gradeLoan = operation('grade-loan', 'check-cure-route', async (state, call) => {
  const result = await call('cbplus', 'POST', endpoints.eligibility(state.userId), {
    body: {
      appVersion, flowCode, reentry: false, isWow: false, bankAccountId: state.bankAccountId,
      bankAccountNumber: '1111222233330000', bankRoutingNumber: '120945333', ipAddress: '255.255.255.255',
      testValues: {
        loanAppBadLoanCount: 0, bypassCreditReportPullCheck: false,
        forceBvIdentityToThrowException: false, isReturningCbPlusCustomer: false,
        isReturningMlPlusCustomer: false, bypassLoanStatusCategoryCheck: false,
        clientCountForBankAccount: 1, cashAdvanceDelinquentDays: 0, forceBvAuthFailure: false,
        loanAppUniqueSsnCount: 1, lasLoTulScore: 0.99,
        bypassCheckUniqueLoanAndUserSsnCountByAccountNumberRule: true, forceExecuteLasLoTulScore: true,
        bvAccountDaysSinceRefresh: 1, forceInfoIdentityCheckSuccess: true,
        verificationIdDocumentStatus: 'PASSED', giactAccountResponseCode: '_1111',
        giactCustomerResponseCode: 'CA11', forceBvHasIdentitySuccess: true,
        bypassCheckActivePlusLoanRule: true, lastPaidOffCbPlusLoanPastApprovedDays: 61,
        sharedDeviceIdClientCount: 0, bvDataMode: 'FETCH_PROVIDER',
      },
    },
  });
  verify(result?.body?.decisionType === 'FirstLoanLasLoTul', 'Loan grading did not produce FirstLoanLasLoTul.');
});

export const startApplication = operation('start-application', 'grade-loan', async (state, call) => {
  const result = await call('cbplus', 'PUT', endpoints.application(state.userId), {
    body: { flowCode, appVersion, mockLoanStartDate: null, optOutMembership: false },
  });
  state.applicationId = required(result?.body?.applicationId, 'CBL06 application ID');
  if (result.body.ancillaryDetails?.isNewTexasFlow === true) {
    throw new OperationError('new_texas_flow', 'The application requires standalone CB+ onboarding.');
  }
  const terms = result.body.agreements?.find((agreement) => agreement.name === 'MoneyLion Wallet Terms & Conditions');
  state.walletDocumentId = required(terms?.documentId, 'wallet agreement ID');
});

export const activateMembership = operation('activate-membership', 'start-application', async (state, call) => {
  const result = await call('cbplus', 'POST', endpoints.ancillary(state.applicationId), {
    headers: { 'x-request-platform': 'ios', 'x-request-os': 'ios' },
    body: { appVersion, ipAddress: '192.168.1.1', documentId: state.walletDocumentId },
  });
  verify(result?.applicationId === state.applicationId, 'Membership activation returned a different application.');
});

export const withdrawApplication = operation('withdraw-application', 'confirm-membership', async (state, call) => {
  const result = await call('cbplus', 'POST', endpoints.withdrawApplication(state.userId));
  verify(result?.body?.userId === state.userId, 'The application withdrawal could not be confirmed.');
});

export const verifyWithdrawal = operation('verify-withdrawal', 'withdraw-application', async (state, call) => {
  const result = await call('cbplus', 'GET', endpoints.latestApplicationStatus(state.userId));
  verify(result?.body?.application?.status === 'WITHDRAWN', 'The latest application is not withdrawn.');
});
