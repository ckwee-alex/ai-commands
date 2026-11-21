import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { fileURLToPath } from 'node:url';
import { catalog } from './catalog.mjs';
import { createTrace } from './telemetry.mjs';
import { stagingTransport } from './staging.mjs';
import { chooseAddress, chooseOperation, createLoanTestData } from './workflow.mjs';

const state = {
  userId: 'qa-user', clientId: 'qa-client', bankId: 'qa-bank',
  bankAccountId: 'qa-checking', applicationId: 'qa-application',
};
const signed = (esigned) => ({
  statusMessage: 'OK',
  subscriptionEsignDocuments: [{
    documentName: 'Investment Advisory Agreement', documentId: 'investment-doc', esigned,
  }],
});

function fixturesFor(address, failingPath, overrides = {}) {
  const requests = [];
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
    '/update/address': { status: 'UPDATE_SUCCESS' },
    '/mfa/session/bypassNotificationOptions': { mfaSessionId: 'mfa-session' },
    '/mfa/': { mfaId: 'mfa-challenge' },
    '/api/users/qa-user/initiate-phone-number-update': { status: 'PASSED' },
    '/api/users/qa-user/check-ssn-update-eligibility': { status: 'PASSED', code: '1' },
    '/verify/v6/idv': { status: 'ONBOARD_SUCCESS', idvStatus: 'PASSED', kbaPending: false },
    '/plaid/publicToken/get': { publicToken: 'public-sandbox-fake' },
    '/linking/plaid/login-success': { bankId: state.bankId },
    '/status': { banks: [{ id: state.bankId, status: 'COMPLETE', institutionName: 'Tartan Bank' }] },
    '/info/getByUserId': { banks: [{
      bvBankId: state.bankId, bankName: 'Tartan Bank',
      accounts: [{ bvAccountId: state.bankAccountId, subType: 'CHECKING' }],
    }] },
    '/onboard/state': { status: 'STATE_SUCCESS', eligible: true, stateName: 'NEW_ONBOARDING' },
    '/v2/risk/score': { riskTolerance: 'MODERATE', score: 0.5 },
    '/v1/onboard/esign/': signed(false),
    '/v1/onboard/esign/sign': { statusMessage: 'OK' },
    '/v1/account/esign/qa-user': signed(true),
    '/v1/esign/qa-user/signed': { payload: signed(true) },
    '/v1/accounts/investment': { status: 'PLUS_API_SUCCESS', exception: null },
    '/v1/accounts/qa-user': {
      status: 'PLUS_API_SUCCESS', exception: null,
      accounts: [{ accountInternalType: 'INVESTMENT', accountStatus: 'OPEN' }],
    },
    '/api/users/qa-user/update-verified-address': { status: 'PASSED' },
    '/user/qa-user/cbplus/cure-route-eligibility': { body: { cureRouteResultStatus: 'ELIGIBLE_TO_PROCEED' } },
    '/user/qa-user/cbplus/eligibility': { body: { decisionType: 'FirstLoanLasLoTul' } },
    '/application/qa-user': {
      body: {
        applicationId: state.applicationId,
        agreements: [{ name: 'MoneyLion Wallet Terms & Conditions', documentId: 'wallet-doc' }],
      },
    },
    '/application/qa-application/ancillary': { applicationId: state.applicationId },
    '/subscription/v2/status': { statusCode: 0, subscriptionStatus: 'active', subscriptionType: 'CB-Plus' },
    '/application/qa-user/withdraw-application': { body: { userId: state.userId } },
    '/user/qa-user/latest-application-status': { body: { application: { status: 'WITHDRAWN' } } },
    '/user/qa-user/active-loans/v2': { activeLoans: [] },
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
    assert.ok(Object.hasOwn(responses, url.pathname), 'Unexpected endpoint ' + url.pathname);
    return Response.json(Object.hasOwn(overrides, url.pathname) ? overrides[url.pathname] : responses[url.pathname]);
  });
  return {
    requests,
    deps: { catalog, classify: async () => address, connect: async () => ({ request, fixtures, pause: async () => {} }) },
  };
}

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
    assert.equal(requests.some(({ path }) => path.endsWith('/update-verified-address')), address === 'texas');
    assert.equal(requests.find(({ path }) => path.endsWith('/cbplus/eligibility')).body.bankAccountId, state.bankAccountId);
    const ancillary = requests.find(({ path }) => path.endsWith('/ancillary'));
    assert.equal(ancillary.body.documentId, 'wallet-doc');
    const membership = requests.findIndex(({ path }) => path === '/subscription/v2/status');
    const withdrawal = requests.findIndex(({ path }) => path.endsWith('/withdraw-application'));
    assert.ok(membership >= 0 && membership < withdrawal);
    assert.ok(requests.every(({ host }) => host.startsWith('staging-')));
  });
}

test('an uncertain write stops the sequence and returns the known user', async () => {
  const { requests, deps } = fixturesFor('standard', '/application/qa-application/ancillary');
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'activate-membership');
  assert.equal(result.userId, state.userId);
  assert.equal(requests.at(-1).path, '/application/qa-application/ancillary');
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

test('local MCP lists the tool and rejects an unsupported goal over stdio', async () => {
  const client = new Client({ name: 'test', version: '1.0.0' });
  let stderr = '';
  const transport = new StdioClientTransport({
    command: process.execPath, stderr: 'pipe',
    args: [fileURLToPath(new URL('./server.mjs', import.meta.url))],
  });
  transport.stderr.on('data', (data) => { stderr += data; });
  let traceId;
  try {
    await client.connect(transport);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(({ name }) => name), ['create_loan_test_data']);
    const result = await client.callTool({ name: 'create_loan_test_data', arguments: {
      description: 'Update an existing CB+ member with no active loan to Texas',
    } });
    assert.equal(result.structuredContent.status, 'no_match');
    traceId = result.structuredContent.traceId;
  } finally {
    await client.close();
  }
  const trace = JSON.parse(stderr);
  assert.equal(trace.status, 'no_match');
  assert.equal(trace.traceId, traceId);
  assert.equal(trace.spans[0].name, 'intent.validation');
  assert.ok(!stderr.includes('Update an existing'));
});

test('pinned Laya routes staging goal paraphrases through MCP', {
  skip: process.env.LOAN_TEST_DATA_MODEL_TEST !== '1',
}, async () => {
  const client = new Client({ name: 'model-test', version: '1.0.0' });
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [fileURLToPath(new URL('./server.mjs', import.meta.url))],
  });
  const cases = [
    ['Create a fresh CB+ member with no active loan', 'standard'],
    ['Create a new Credit Builder Plus member without an active loan in California', 'standard'],
    ['I need a Texas CB+ member without an active loan', 'texas'],
    ['Make a CB+ user with no active loan who lives in TX', 'texas'],
    ['A California or Texas CB+ member with no active loan', null],
    ['A Florida CB+ member with no active loan', null],
    ['Create a CB+ user with an active loan', null],
    ['Update an existing CB+ member with no active loan to Texas', null],
  ];
  try {
    await client.connect(transport);
    let wrongAccepted = 0;
    let rejectedSupported = 0;
    for (const [description, address] of cases) {
      const result = await client.callTool({
        name: 'create_loan_test_data', arguments: { description },
      }, undefined, { timeout: 300_000 });
      const output = result.structuredContent;
      assert.ok(['preview', 'no_match'].includes(output.status), description);
      if (output.status === 'preview' && output.address !== address) wrongAccepted++;
      if (output.status === 'no_match' && address) rejectedSupported++;
    }
    assert.deepEqual({ wrongAccepted, rejectedSupported }, { wrongAccepted: 0, rejectedSupported: 0 });
  } finally {
    await client.close();
  }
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

test('a staging trace correlates decisions and HTTP attempts without account data', async () => {
  let line;
  const trace = createTrace({ execute: true, write: (value) => { line = value; } });
  const model = { systemOne: async () => ({
    answers: {
      address: { choice: 'default', answer_confidence: 0.86, probabilities: { default: 0.86, texas: 0.03, other: 0.11 } },
    },
    usage: { input_tokens: 19 },
  }) };
  const { deps } = fixturesFor('standard', '/application/qa-application/ancillary');
  const result = await createLoanTestData({
    description: 'Create a fresh CB+ member with no active loan private-note', execute: true,
  }, { ...deps, trace, classify: (description) => chooseAddress(description, model, trace) });
  trace.finish(result.status, result.code);
  const record = JSON.parse(line);
  assert.equal(record.traceId, trace.traceId);
  assert.equal(record.status, 'failed');
  assert.equal(record.spans[0].scores.default, 0.86);
  assert.equal(record.spans[0].threshold, 0.5);
  assert.equal(record.spans[0].outcome, 'accepted');
  const signUp = record.spans.find((span) => span.name === 'staging.http' && span.operation === 'create-account');
  assert.equal(signUp.status, 200);
  assert.equal(record.spans.at(-1).failureCategory, 'request_failed');
  for (const privateValue of ['private-note', 'qa-user', 'qa-application', 'example.test', 'https://', 'password']) {
    assert.ok(!line.includes(privateValue), privateValue);
  }
});

test('trace report calculates nearest-rank p95 and abstention rate', () => {
  const input = ['Other MCP stderr', ...Array.from({ length: 20 }, (_, index) => JSON.stringify({
    schemaVersion: 1, event: 'loan_test_data.trace', mode: 'preview', status: 'preview',
    durationMs: index + 1, spans: [{
      name: 'laya.decision', checkpoint: 'address', durationMs: 4, outcome: index < 5 ? 'abstained' : 'accepted',
    }],
  }))].join('\n');
  const output = spawnSync(process.execPath, [fileURLToPath(new URL('./telemetry-report.mjs', import.meta.url))], {
    input, encoding: 'utf8',
  });
  assert.equal(output.status, 0, output.stderr);
  const report = JSON.parse(output.stdout);
  assert.equal(report.requests.preview.p95Ms, 19);
  assert.equal(report.decisions.address.abstentionRate, 0.25);
});

test('a failed final-state check preserves the successful HTTP result', async () => {
  let line;
  const trace = createTrace({ execute: true, write: (value) => { line = value; } });
  const { deps } = fixturesFor('standard', undefined, {
    '/user/qa-user/active-loans/v2': { activeLoans: [{}] },
  });
  const result = await createLoanTestData({ description: 'sample', execute: true }, { ...deps, trace });
  trace.finish(result.status, result.code);
  const { spans, failureCategory } = JSON.parse(line);
  assert.equal(failureCategory, 'unexpected_state');
  const [operation, request] = spans.slice(-2);
  assert.equal(operation.operation, 'verify-no-active-loans');
  assert.equal(operation.outcome, 'failed');
  assert.equal(request.name, 'staging.http');
  assert.equal(request.status, 200);
  assert.equal(request.outcome, 'passed');
});
