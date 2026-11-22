import assert from 'node:assert/strict';
import { test } from 'node:test';

import { catalog } from '../catalog.mjs';
import { stagingTransport } from '../staging.mjs';
import { chooseAddress, chooseOperation, createLoanTestData } from '../workflow.mjs';

const state = {
  userId: 'qa-user', clientId: 'qa-client', bankId: 'qa-bank',
  bankAccountId: 'qa-checking', applicationId: 'qa-application',
};
const withdrawalPath = '/application/qa-user/withdraw-application';
const applicationStatusPath = '/user/qa-user/latest-application-status';
const activeLoansPath = '/user/qa-user/active-loans/v2';
const membershipStatusPath = '/subscription/v2/status';

test('preview and no match skip the staging connection', async () => {
  for (const address of ['standard', 'texas', null]) {
    const result = await createLoanTestData({ description: 'sample' }, {
      catalog, classify: async () => address, connect: async () => assert.fail('Staging connection opened'),
    });
    if (!address) {
      assert.equal(result.status, 'no_match');
      continue;
    }
    assert.equal(result.status, 'preview');
    assert.ok(result.operations.includes(address === 'texas' ? 'set-texas-address' : 'keep-standard-address'));
    assert.equal(result.operations.at(-1), 'verified');
  }
});

for (const address of ['standard', 'texas']) {
  test('creates and verifies the ' + address + ' staging journey', async () => {
    const { requests, deps } = fixturesFor(address);
    const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
    assert.equal(result.status, 'created', JSON.stringify(result));
    assert.equal(result.userId, state.userId);
    assert.equal(result.activeLoan, false);
    assert.match(result.email, /@example\.test$/);
    const signup = requests.find(({ path }) => path === '/api/sign-up');
    assert.equal(signup.body.password, 'Moneylion1!');
    assert.equal(signup.body.confirmPassword, signup.body.password);
    const initialPiiRead = requests.findIndex(({ path }) => path === '/retrieve/pii/qa-user');
    const finalPiiRead = requests.findLastIndex(({ path }) => path === '/retrieve/pii/qa-user');
    const addressUpdate = requests.findIndex(({ path }) => path === '/update/address');
    const phoneUpdate = requests.findIndex(({ path }) => path.endsWith('/initiate-phone-number-update'));
    const idv = requests.findIndex(({ path }) => path === '/verify/v6/idv');
    assert.ok(initialPiiRead >= 0 && initialPiiRead < addressUpdate);
    assert.ok(phoneUpdate < finalPiiRead && finalPiiRead < idv);
    assert.deepEqual(requests.find(({ path }) => path === '/info/getByUserId').body, {
      userId: state.userId, level: ['bank'], models: ['lasic2'], options: { bankStatus: ['COMPLETE'] },
    });
    assert.equal(requests.some(({ path }) => path.endsWith('/update-verified-address')), address === 'texas');
    assert.equal(requests.find(({ path }) => path.endsWith('/cbplus/eligibility')).body.bankAccountId, state.bankAccountId);
    const ancillary = requests.find(({ path }) => path.endsWith('/ancillary'));
    assert.equal(ancillary.body.documentId, 'wallet-doc');
    const membership = requests.findIndex(({ path }) => path === membershipStatusPath);
    const withdrawal = requests.findIndex(({ path }) => path === withdrawalPath);
    assert.ok(membership >= 0 && membership < withdrawal);
    assert.ok(requests.every(({ host }) => host.startsWith('staging-')));
  });
}

const finalStateCases = [
  {
    name: 'the application is still pending',
    finalState: { applicationStatus: 'PENDING' },
    operation: 'verify-withdrawal',
    path: applicationStatusPath,
  },
  {
    name: 'the account has an active loan',
    finalState: { activeLoans: [{ loanId: 'qa-loan' }] },
    operation: 'verify-no-active-loans',
    path: activeLoansPath,
  },
  {
    name: 'membership is inactive after withdrawal',
    finalState: { membershipStatus: 'inactive' },
    operation: 'verified',
    path: membershipStatusPath,
  },
];

for (const { name, finalState, operation, path } of finalStateCases) {
  test('fails final verification when ' + name, async () => {
    const { requests, deps } = fixturesFor('standard', undefined, { finalState });
    const result = await createLoanTestData({ description: 'sample', execute: true }, deps);

    assert.equal(result.status, 'failed');
    assert.equal(result.code, 'unexpected_state');
    assert.equal(result.operation, operation);
    assert.equal(result.userId, state.userId);
    assert.ok(result.completed.includes('withdraw-application'));
    assert.ok(!result.completed.includes(operation));
    assert.equal(requests.at(-1).path, path);
  });
}

test('stops before ancillary when the application requires standalone CB+ onboarding', async () => {
  const { requests, deps } = fixturesFor('texas', undefined, { newTexasFlow: true });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.code, 'new_texas_flow');
  assert.equal(result.operation, 'start-application');
  assert.equal(result.userId, state.userId);
  assert.equal(requests.at(-1).path, '/application/qa-user');
});

test('an uncertain write stops the sequence and returns the known user', async () => {
  const { requests, deps } = fixturesFor('standard', '/application/qa-application/ancillary');
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'activate-membership');
  assert.equal(result.userId, state.userId);
  assert.equal(requests.at(-1).path, '/application/qa-application/ancillary');
});

test('signs unsigned Core IDV agreements before retrying IDV', async () => {
  const { requests, deps } = fixturesFor('standard', undefined, { unsignedIdvAttempts: 1 });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'created', JSON.stringify(result));
  const idv = requests.findIndex(({ path }) => path === '/verify/v6/idv');
  const recovery = requests.slice(idv, idv + 4);
  assert.deepEqual(recovery.map(({ path }) => path), [
    '/verify/v6/idv', '/v2/onboard/esign/', '/v1/onboard/esign/sign', '/verify/v6/idv',
  ]);
  assert.deepEqual(recovery[2].body.documentIds, ['unsigned-core-doc']);
  assert.deepEqual(recovery[0].body, recovery[3].body);
});

test('stops after three attempts to recover unsigned Core IDV agreements', async () => {
  const { requests, deps } = fixturesFor('standard', undefined, { unsignedIdvAttempts: 4 });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'complete-core-onboarding');
  assert.equal(requests.filter(({ path }) => path === '/v2/onboard/esign/').length, 3);
  assert.equal(requests.filter(({ path }) => path === '/verify/v6/idv').length, 4);
  assert.equal(requests.at(-1).path, '/verify/v6/idv');
});

test('stops without retrying an unconfirmed IDV write', async () => {
  const { requests, deps } = fixturesFor('standard', '/verify/v6/idv');
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'complete-core-onboarding');
  assert.equal(requests.filter(({ path }) => path === '/verify/v6/idv').length, 1);
  assert.equal(requests.at(-1).path, '/verify/v6/idv');
});

test('an uncertain signup returns its generated email and stops before the next operation', async () => {
  const { requests, deps } = fixturesFor('standard', '/api/sign-up');
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  const signup = requests.at(-1);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'create-account');
  assert.equal(signup.path, '/api/sign-up');
  assert.equal(result.email, signup.body.email);
  assert.equal(result.userId, undefined);
});

test('unsupported prompt never reaches the classifier or staging', async () => {
  const model = { systemOne: () => assert.fail('Classifier called') };
  for (const prompt of [
    'Update an existing CB+ member with no active loan to Texas',
    'Give me an active CB+ loan',
    'Create a fresh CB+ member with no active loan and an active CB+ loan in Texas',
  ]) {
    assert.equal(await chooseAddress(prompt, model), null);
  }
});

test('a qualified no-loan request can still select the Texas address', async () => {
  const model = { systemOne: async () => ({
    answers: { address: { choice: 'texas', answer_confidence: 0.9 } },
  }) };
  assert.equal(await chooseAddress('Create a CB+ member with no active CB+ loan in Texas', model), 'texas');
});

test('each checkpoint restricts Laya to eligible operations and stops after an unclear choice', async () => {
  const writes = [];
  const choiceSets = [];
  function step(id, requires, provides = id) {
    return { id, requires, provides, run: async () => writes.push(id) };
  }
  const branching = [
    step('account', []),
    step('route-a', ['account'], 'route-complete'),
    step('route-b', ['account'], 'route-complete'),
    step('verify-a', ['route-complete'], 'verified'),
    step('verify-b', ['route-complete'], 'verified'),
  ];
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    catalog: branching,
    classify: async () => 'standard',
    connect: async () => ({}),
    decide: (checkpoint) => chooseOperation(checkpoint, {
      async systemOne(state, questions) {
        assert.equal(state.goal, 'sample');
        assert.ok(state.confirmed.includes('account'));
        choiceSets.push(Object.keys(questions.next.criteria).filter((id) => id !== 'unsupported'));
        return {
          answers: { next: choiceSets.length === 1
            ? { choice: 'route-b', answer_confidence: 0.9 }
            : { choice: 'verify-a', answer_confidence: 0.6 } },
        };
      },
    }),
  });
  assert.deepEqual(choiceSets, [['route-a', 'route-b'], ['verify-a', 'verify-b']]);
  assert.deepEqual(writes, ['account', 'route-b']);
  assert.equal(result.code, 'ambiguous_checkpoint');
});

function fixturesFor(address, failingPath, { unsignedIdvAttempts = 0, newTexasFlow = false, finalState = {} } = {}) {
  const requests = [];
  const pii = { status: 'GET_SUCCESS', message: 'Success', address: null, phoneNumber: null };
  const responses = {
    '/api/authorize': {},
    '/linking/initiate': {},
    '/transaction/inject': {},
    '/enrich': {},
    '/v2/risk/questions': {},
    '/v2/risk/answers': {},
    '/api/sign-up': { userId: state.userId },
    '/api/users/qa-user/client-id': { clientId: state.clientId },
    '/onboard/subscription/createSignEsign': { status: 'SUCCESS' },
    '/api/users/qa-user/update-date-of-birth': { code: '1' },
    '/retrieve/pii/qa-user': pii,
    '/update/address': { status: 'UPDATE_SUCCESS' },
    '/mfa/session/bypassNotificationOptions': { mfaSessionId: 'mfa-session' },
    '/mfa/': { mfaId: 'mfa-challenge' },
    '/api/users/qa-user/initiate-phone-number-update': { status: 'PASSED' },
    '/api/users/qa-user/check-ssn-update-eligibility': { status: 'PASSED', code: '1' },
    '/verify/v6/idv': { status: 'ONBOARD_SUCCESS', idvStatus: 'PASSED', kbaPending: false },
    '/v2/onboard/esign/': {
      mandatoryEsignDocuments: [
        { documentId: 'signed-core-doc', esigned: true },
        { documentId: 'unsigned-core-doc', esigned: false },
      ],
    },
    '/plaid/publicToken/get': { publicToken: 'public-sandbox-fake' },
    '/linking/plaid/login-success': { bankId: state.bankId },
    '/status': { banks: [{ id: state.bankId, status: 'COMPLETE', institutionName: 'Tartan Bank' }] },
    '/info/getByUserId': { banks: [{
      bvBankId: state.bankId, bankName: 'Tartan Bank',
      accounts: [{ bvAccountId: state.bankAccountId, subType: 'CHECKING' }],
    }] },
    '/onboard/state': { status: 'STATE_SUCCESS', eligible: true, stateName: 'NEW_ONBOARDING' },
    '/v2/risk/score': { exception: null, riskTolerance: 'MODERATE', score: 0.5 },
    '/v1/onboard/esign/': signed(false),
    '/v1/onboard/esign/sign': { statusMessage: 'OK' },
    '/v1/account/esign/qa-user': signed(true),
    '/v1/esign/qa-user/signed': { payload: signed(true) },
    '/v1/accounts/investment': { status: 'PLUS_API_SUCCESS', exception: null },
    '/v1/accounts/qa-user': {
      status: 'PLUS_API_SUCCESS', exception: null,
      accounts: [{ accountInternalType: 'INVESTMENT', accountStatus: 'OPEN' }],
    },
    '/api/users/qa-user/update-verified-address': { status: 'PASSED', code: '1' },
    '/user/qa-user/cbplus/cure-route-eligibility': { body: { cureRouteResultStatus: 'ELIGIBLE_TO_PROCEED' } },
    '/user/qa-user/cbplus/eligibility': { body: { decisionType: 'FirstLoanLasLoTul' } },
    '/application/qa-user': {
      body: {
        applicationId: state.applicationId,
        ancillaryDetails: { isNewTexasFlow: newTexasFlow },
        agreements: newTexasFlow ? [] : [{ name: 'MoneyLion Wallet Terms & Conditions', documentId: 'wallet-doc' }],
      },
    },
    '/application/qa-application/ancillary': { applicationId: state.applicationId },
    [membershipStatusPath]: { statusCode: 0, subscriptionStatus: 'active', subscriptionType: 'CB-Plus' },
    [withdrawalPath]: { body: { userId: state.userId } },
    [applicationStatusPath]: { body: { application: { status: finalState.applicationStatus ?? 'WITHDRAWN' } } },
    [activeLoansPath]: { activeLoans: finalState.activeLoans ?? [] },
  };
  const fixtures = {
    phone: '2025550100', verificationCode: '1234',
    emailDomain: 'example.test', authClientId: 'dev-client', bvKey: 'key', bvSecret: 'secret', bveKey: 'key',
  };
  const request = stagingTransport(fixtures, async (url, options) => {
    const body = options.body && JSON.parse(options.body);
    requests.push({ path: url.pathname, method: options.method, body, host: url.hostname });
    if (url.pathname === failingPath) throw new Error('network timeout');
    if (url.pathname === '/user/pcd5/mock') return new Response(null, { status: 204 });
    if (url.pathname === '/verify/v6/idv' && unsignedIdvAttempts > 0) {
      unsignedIdvAttempts--;
      return Response.json({ status: 'ERR_IDV_AGREEMENTS_NOT_SIGNED' });
    }
    if (url.pathname === '/update/address') pii.address = body.coreOnboardAddress;
    if (url.pathname.endsWith('/initiate-phone-number-update')) pii.phoneNumber = body.phoneNumber;
    if (url.pathname === withdrawalPath && finalState.membershipStatus) {
      responses[membershipStatusPath].subscriptionStatus = finalState.membershipStatus;
    }
    assert.ok(Object.hasOwn(responses, url.pathname), 'Unexpected endpoint ' + url.pathname);
    return Response.json(responses[url.pathname]);
  });
  return {
    requests,
    deps: { catalog, classify: async () => address, connect: async () => ({ request, fixtures, pause: async () => {} }) },
  };
}

function signed(esigned) {
  return {
    statusMessage: 'OK',
    subscriptionEsignDocuments: [{
      documentName: 'Investment Advisory Agreement', documentId: 'investment-doc', esigned,
    }],
  };
}
