import { randomInt, randomUUID } from 'node:crypto';
import { setTimeout as sleep } from 'node:timers/promises';

import { OperationError } from './workflow.mjs';

const appVersion = '7.154.0';
const source = 'qaKarate';
const flowCode = 'CBL06';
const institutionProviderId = 8822;
const investmentProduct = 'INVESTMENTPROFILE';
const investmentAgreement = 'Investment Advisory Agreement';

export const catalog = [
  operation('authorize-signup', null, async (state, call, fixtures) => {
    state.sessionId = randomUUID();
    await call('auth', 'POST', '/api/authorize', {
      headers: { 'x-session-id': state.sessionId },
      body: {
        clientId: fixtures.authClientId, redirectUri: 'https://web.moneylion.dev/auth/callback',
        responseType: 'code', scope: 'profile', state: randomUUID(),
      },
    });
  }),
  operation('create-account', 'authorize-signup', async (state, call, fixtures) => {
    const email = 'lsrloan' + randomUUID().replaceAll('-', '') + '@' + fixtures.emailDomain;
    state.email = email;
    const password = randomUUID() + 'Q7a!';
    const result = await call('auth', 'POST', '/api/sign-up', {
      headers: {
        'x-client-id': fixtures.authClientId, 'x-device-id': source,
        'x-session-id': state.sessionId, 'x-request-id': randomUUID(),
      },
      body: {
        email, password, confirmPassword: password, firstName: 'John', lastName: 'Smith',
        brand: 'ml', source: 'karateTest', deviceId: 'karateTest', userAgent: 'karateTest',
        requestId: randomUUID(), dob: '02-28-1975', employmentType: 'E', averageGrossMonthlyIncome: 3000,
      },
    });
    state.userId = required(result?.userId, 'user ID');
  }),
  operation('read-client-id', 'create-account', async (state, call) => {
    const result = await call('user', 'GET', userPath(state, 'client-id'));
    state.clientId = required(result?.clientId, 'client ID');
  }),
  operation('sign-core-documents', 'read-client-id', async (state, call) => {
    const result = await call('subscription', 'POST', '/onboard/subscription/createSignEsign', {
      body: { userId: state.userId, source: 'mobileapi', signerIPAddr: '172.168.1.1' },
    });
    verify(result?.status === 'SUCCESS', 'Core documents were not signed.');
  }),
  operation('set-birth-date', 'sign-core-documents', async (state, call) => {
    const result = await call('user', 'PUT', userPath(state, 'update-date-of-birth'), {
      headers: { 'x-source': 'qds' }, body: { dateOfBirth: '02-28-1975' },
    });
    verify(result?.code === '1', 'The date of birth update failed.');
  }),
  operation('set-core-address', 'set-birth-date', async (state, call) => {
    const result = await call('lifecycle', 'POST', '/update/address', {
      body: {
        userId: state.userId, source: 'mobileapi', requestId: randomUUID(),
        coreOnboardAddress: {
          addressLine1: '200 Brannan St', addressLine2: 'Apt 210', city: 'San Francisco',
          state: 'CA', postalCode: '94107', countryIsoCode: 'US', countryCode: '1', countryName: 'United States',
        },
      },
    });
    verify(result?.status === 'UPDATE_SUCCESS', 'Core onboarding did not accept the staging address.');
  }),
  operation('start-qa-phone-session', 'set-core-address', async (state, call, fixtures) => {
    const result = await call('mfa', 'POST', '/mfa/session/bypassNotificationOptions', {
      body: {
        userId: state.userId, deliveryTarget: fixtures.phone, eventType: 'UPDATE_PHONENUMBER',
        tokenRequestAttempts: null, duration: null, recommendationId: null,
      },
    });
    state.mfaSessionId = required(result?.mfaSessionId, 'QA phone session ID');
  }),
  operation('request-qa-phone-challenge', 'start-qa-phone-session', async (state, call) => {
    const result = await call('mfa', 'POST', '/mfa/', {
      headers: { 'x-source': 'mobileapp' },
      body: { mfaSessionId: state.mfaSessionId, duration: 1000000, attempts: null, requestId: null },
    });
    state.mfaId = required(result?.mfaId, 'QA phone challenge ID');
  }),
  operation('verify-qa-phone', 'request-qa-phone-challenge', async (state, call, fixtures, signal, pause) => {
    const result = await call('user', 'POST', userPath(state, 'initiate-phone-number-update'), {
      body: {
        phoneNumber: fixtures.phone,
        mfaVerification: { mfaId: state.mfaId, mfaVerificationCode: fixtures.verificationCode, returnContact: true },
      },
    });
    verify(result?.status === 'PASSED', 'The staging phone update did not pass verification.');
    await pause(7000, undefined, { signal });
  }),
  operation('check-test-ssn', 'verify-qa-phone', async (state, call) => {
    const areaIndex = randomInt(1, 899);
    const area = areaIndex >= 666 ? areaIndex + 1 : areaIndex;
    const ssn = String(area).padStart(3, '0') +
      String(randomInt(1, 100)).padStart(2, '0') + String(randomInt(1, 10000)).padStart(4, '0');
    const result = await call('user', 'POST', userPath(state, 'check-ssn-update-eligibility'), {
      headers: { 'x-source': 'mobileapi' }, body: { ssn },
    });
    verify(result?.status === 'PASSED' && result.code === '1', 'The staging identity value is not available.');
    state.ssn = ssn;
  }),
  operation('complete-core-onboarding', 'check-test-ssn', async (state, call, fixtures, signal, pause) => {
    const result = await call('lifecycle', 'POST', '/verify/v6/idv', {
      body: { userId: state.userId, source: 'mobileapi', appVersion, ssn: state.ssn },
    });
    verify(result?.status === 'ONBOARD_SUCCESS' && result.idvStatus === 'PASSED' &&
      result.kbaPending === false, 'Core onboarding did not pass verification.');
    delete state.ssn;
    await pause(5000, undefined, { signal });
  }),
  operation('initiate-bank-link', 'complete-core-onboarding', async (state, call) => {
    state.bvMainSession = randomUUID();
    state.bvSubSession = randomUUID();
    await call('bv', 'GET', '/linking/initiate', {
      query: {
        userId: state.userId, source, institutionProviderId,
        bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession,
      },
    });
  }),
  operation('request-sandbox-bank-token', 'initiate-bank-link', async (state, call) => {
    const result = await call('bv', 'POST', '/plaid/publicToken/get', {
      body: { clientId: state.clientId, institutionProviderId, source },
    });
    state.bankToken = required(result?.publicToken, 'sandbox bank token');
    verify(state.bankToken.startsWith('public-sandbox-'), 'The bank token is not from the sandbox.');
  }),
  operation('link-ach-bank', 'request-sandbox-bank-token', async (state, call) => {
    const result = await call('bv', 'POST', '/linking/plaid/login-success', {
      body: {
        userId: state.userId, publicToken: state.bankToken, source, institutionProviderId,
        bvMainSession: state.bvMainSession, bvSubSession: state.bvSubSession, isParallelLinking: false,
      },
    });
    state.bankId = required(result?.bankId, 'linked bank ID');
  }),
  operation('wait-for-linked-bank', 'link-ach-bank', async (state, call, fixtures, signal, pause) => {
    for (let attempt = 0; attempt < 40; attempt++) {
      const result = await call('bv', 'GET', '/status', {
        query: { userId: state.userId, source, bankId: state.bankId },
      });
      const bank = result?.banks?.find((candidate) => candidate.id === state.bankId);
      if (bank?.status === 'COMPLETE') {
        state.bankName = required(bank.institutionName, 'linked bank name');
        return;
      }
      if (attempt < 39) await pause(3000, undefined, { signal });
    }
    verify(false, 'The linked bank did not reach COMPLETE.');
  }),
  operation('read-checking-account', 'wait-for-linked-bank', async (state, call) => {
    const result = await call('bankInfo', 'POST', '/info/getByUserId', {
      body: { userId: state.userId, level: ['bank', 'account'], models: ['lasic2', 'pcd5'] },
    });
    const bank = result?.banks?.find((candidate) => candidate.bankName === state.bankName);
    verify(bank?.bvBankId === state.bankId, 'Bank enrichment returned a different bank.');
    const checking = bank.accounts?.find((account) => account.subType === 'CHECKING');
    state.bankAccountId = required(checking?.bvAccountId, 'checking account ID');
  }),
  operation('inject-paycheck', 'read-checking-account', async (state, call) => {
    await call('bv', 'POST', '/transaction/inject', {
      body: {
        clientId: state.clientId, source: 'qa', bankId: state.bankId, accountId: state.bankAccountId,
        transactions: [{
          amount: 508.49, simpleDescription: 'Direct Deposit ME MCCANDLESS LL Payroll',
          description: 'Direct Deposit ME MCCANDLESS LL Payroll', category: ['Food and Drink', 'Restaurants'],
          merchantCode: 'DDMMLLP', date: new Date(Date.now() - 5 * 86400000).toISOString().replace(/\.\d{3}Z$/, 'Z'),
        }],
      },
    });
  }),
  operation('enrich-bank', 'inject-paycheck', async (state, call) => {
    await call('bve', 'POST', '/enrich', {
      body: { bankId: state.bankId, clientId: state.clientId, enrich: 1, service: 'Linking', userId: state.userId },
    });
  }),
  operation('set-test-income', 'enrich-bank', async (state, call, fixtures, signal, pause) => {
    const date = (days) => new Date(Date.now() + days * 86400000).toISOString().slice(0, 10);
    await call('bve', 'POST', '/user/pcd5/mock', {
      status: 204,
      body: {
        clientId: state.clientId,
        pcd5User: { pcd5SummaryList: [{
          accountType: 'externalaccount', bvAccountId: state.bankAccountId, dailyIncome: 10000,
          pcdIncome: 10000, lastPayCheckAmount: 10000, isTargetIncome: true,
          lastPayCheckDate: date(-20), nextPayCheckDate: date(7), nextPayCheckDate2: date(30),
          tagger: 'monthly', paycheckStatus: 'active',
        }] },
      },
    });
    await pause(5000, undefined, { signal });
  }),
  operation('check-investment-onboarding', 'set-test-income', async (state, call) => {
    const result = await call('lifecycle', 'POST', '/onboard/state', {
      body: { userId: state.userId, source: 'mobileapi', appVersion, productName: investmentProduct },
    });
    verify(result?.status === 'STATE_SUCCESS' && result.eligible === true &&
      result.stateName === 'NEW_ONBOARDING', 'Investment onboarding is unavailable for this account.');
  }),
  operation('read-risk-questions', 'check-investment-onboarding', async (state, call) => {
    await call('plus', 'GET', '/v2/risk/questions', { query: { accountType: 'INVESTMENT' } });
  }),
  operation('submit-risk-answers', 'read-risk-questions', async (state, call) => {
    await call('plus', 'PUT', '/v2/risk/answers', {
      body: {
        userId: state.userId,
        answers: {
          timeHorizon: '5c1be9663857e5c1b7f2b19d', riskQ1: '5c1be9663857e5c1b7f2b1a3',
          riskQ2: '5c1be9663857e5c1b7f2b1a9', riskQ3: '5c1be9663857e5c1b7f2b1ad',
          employerIsBroker: 'false', politicallyExposed: 'false',
        },
      },
    });
  }),
  operation('verify-risk-score', 'submit-risk-answers', async (state, call) => {
    const result = await call('plus', 'GET', '/v2/risk/score', { query: { userId: state.userId } });
    verify(result?.riskTolerance === 'MODERATE' && result.score >= 0.45 && result.score <= 0.61,
      'The investment risk score did not match the fixture.');
  }),
  operation('create-investment-documents', 'verify-risk-score', async (state, call) => {
    const result = await call('subscription', 'POST', '/v1/onboard/esign/', {
      body: { userId: state.userId, source: 'mobileapi', productName: investmentProduct, semVerString: '7.96.0' },
    });
    const agreement = result?.subscriptionEsignDocuments?.find((doc) => doc.documentName === investmentAgreement);
    verify(result?.statusMessage === 'OK' && agreement?.esigned === false, 'The unsigned investment agreement is missing.');
    state.investmentDocumentId = required(agreement.documentId, 'investment agreement ID');
  }),
  operation('sign-investment-documents', 'create-investment-documents', async (state, call) => {
    const result = await call('subscription', 'POST', '/v1/onboard/esign/sign', {
      body: {
        userId: state.userId, signature: 'John Smith', source: 'mobileapi',
        signerIPAddr: '172.30.2.33', documentIds: [state.investmentDocumentId],
      },
    });
    verify(result?.statusMessage === 'OK', 'The investment agreement could not be signed.');
  }),
  operation('verify-investment-documents', 'sign-investment-documents', async (state, call) => {
    const user = encodeURIComponent(state.userId);
    const result = await call('plus', 'GET', '/v1/account/esign/' + user, { query: { source: 'karateTest' } });
    verify(result?.subscriptionEsignDocuments?.some((doc) =>
      doc.documentName === investmentAgreement && doc.esigned === true), 'The signed investment agreement is missing.');
    const signed = await call('investment', 'GET', '/v1/esign/' + user + '/signed', {
      headers: { 'x-moneylion-user-id': state.userId },
      query: { productName: investmentProduct, source: 'karateapi' },
    });
    const documents = signed?.payload?.subscriptionEsignDocuments;
    verify(signed?.payload?.statusMessage === 'OK' && documents?.length > 0 &&
      documents.every((doc) => doc.esigned === true),
    'Investment account management did not return signed documents.');
  }),
  operation('create-investment-account', 'verify-investment-documents', async (state, call) => {
    const result = await call('plus', 'POST', '/v1/accounts/investment', { body: { userId: state.userId } });
    verify(result?.status === 'PLUS_API_SUCCESS' && result.exception == null,
      'Investment account creation failed.');
  }),
  operation('verify-investment-account', 'create-investment-account', async (state, call) => {
    const result = await call('plus', 'GET', '/v1/accounts/' + encodeURIComponent(state.userId), {
      query: { showClosedAccounts: false, realTimeBalance: true },
    });
    verify(result?.status === 'PLUS_API_SUCCESS' && result.exception == null &&
      result.accounts?.some((account) => account.accountInternalType === 'INVESTMENT' && account.accountStatus === 'OPEN'),
    'Investment account verification failed.');
  }),
  {
    ...operation('keep-standard-address', 'verify-investment-account', async () => {}, 'standard'),
    provides: 'address-ready',
  },
  {
    ...operation('set-texas-address', 'verify-investment-account', async (state, call) => {
      const result = await call('user', 'POST', userPath(state, 'update-verified-address'), {
        body: {
          addressLine1: '100 Colorado St', addressLine2: 'Casa Grande', postalCode: '79602',
          city: 'Abilene', state: 'TX', country: 'US', agentEmail: state.email,
        },
      });
      verify(result?.status === 'PASSED', 'The verified address did not change to Texas.');
    }, 'texas'),
    provides: 'address-ready',
  },
  operation('check-cure-route', 'address-ready', async (state, call) => {
    const result = await call('cbplus', 'POST', cbpUserPath(state, 'cbplus/cure-route-eligibility'), {
      body: { appVersion, flowCode, entryPoint: source, testValues: {} },
    });
    verify(result?.body?.cureRouteResultStatus === 'ELIGIBLE_TO_PROCEED', 'The account cannot proceed to loan grading.');
  }),
  operation('grade-loan', 'check-cure-route', async (state, call) => {
    const result = await call('cbplus', 'POST', cbpUserPath(state, 'cbplus/eligibility'), {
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
  }),
  operation('start-application', 'grade-loan', async (state, call) => {
    const result = await call('cbplus', 'PUT', '/application/' + encodeURIComponent(state.userId), {
      body: { flowCode, appVersion, mockLoanStartDate: null, optOutMembership: false },
    });
    state.applicationId = required(result?.body?.applicationId, 'CBL06 application ID');
    const terms = result.body.agreements?.find((agreement) => agreement.name === 'MoneyLion Wallet Terms & Conditions');
    state.walletDocumentId = required(terms?.documentId, 'wallet agreement ID');
  }),
  operation('activate-membership', 'start-application', async (state, call) => {
    const result = await call('cbplus', 'POST', '/application/' + encodeURIComponent(state.applicationId) + '/ancillary', {
      headers: { 'x-request-platform': 'ios', 'x-request-os': 'ios' },
      body: { appVersion, ipAddress: '192.168.1.1', documentId: state.walletDocumentId },
    });
    verify(result?.applicationId === state.applicationId, 'Membership activation returned a different application.');
  }),
  operation('confirm-membership', 'activate-membership', membership),
  operation('withdraw-application', 'confirm-membership', async (state, call) => {
    const result = await call('cbplus', 'POST', '/application/' + encodeURIComponent(state.userId) + '/withdraw-application');
    verify(result?.body?.userId === state.userId, 'The application withdrawal could not be confirmed.');
  }),
  operation('verify-withdrawal', 'withdraw-application', async (state, call) => {
    const result = await call('cbplus', 'GET', cbpUserPath(state, 'latest-application-status'));
    verify(result?.body?.application?.status === 'WITHDRAWN', 'The latest application is not withdrawn.');
  }),
  operation('verify-no-active-loans', 'verify-withdrawal', async (state, call) => {
    const result = await call('loan', 'GET', cbpUserPath(state, 'active-loans/v2'), { query: { appVersion } });
    verify(Array.isArray(result?.activeLoans) && result.activeLoans.length === 0,
      'The absence of active loans could not be verified.');
  }),
  operation('verified', 'verify-no-active-loans', membership),
];

function operation(id, previous, action, address) {
  return {
    id, address, requires: previous ? [previous] : [], provides: id,
    async run(state, { request, fixtures, pause = sleep }, signal) {
      const call = (service, method, path, options) =>
        request(service, method, path, { ...options, signal });
      await action(state, call, fixtures, signal, pause);
    },
  };
}

function userPath(state, suffix) {
  return '/api/users/' + encodeURIComponent(state.userId) + '/' + suffix;
}

function cbpUserPath(state, suffix) {
  return '/user/' + encodeURIComponent(state.userId) + '/' + suffix;
}

async function membership(state, call, fixtures, signal, pause) {
  for (let attempt = 0; attempt < 5; attempt++) {
    const result = await call('subscription', 'GET', '/subscription/v2/status', {
      query: { userId: state.userId, source: 'mobileapi', appVersion },
    });
    if (result?.statusCode === 0 && result.subscriptionStatus === 'active' &&
        result.subscriptionType === 'CB-Plus') return;
    if (attempt < 4) await pause(2000, undefined, { signal });
  }
  verify(false, 'An active CB+ membership was not confirmed.');
}

function verify(condition, message) {
  if (!condition) throw new OperationError('unexpected_state', message);
}

function required(value, name) {
  verify(typeof value === 'string' && value.length > 0, 'Missing ' + name + ' in the staging response.');
  return value;
}
