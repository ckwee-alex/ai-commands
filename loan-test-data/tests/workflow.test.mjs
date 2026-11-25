import assert from 'node:assert/strict';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';

import { catalog } from '../catalog.mjs';
import { stagingTransport } from '../staging.mjs';
import { createTrace } from '../telemetry.mjs';
import { chooseFixture, chooseOperation, createLoanTestData } from '../workflow.mjs';

const state = {
  userId: 'qa-user', clientId: 'qa-client', bankId: 'qa-bank', bankAccountId: 'qa-checking',
};
const membershipStatusPath = '/subscription/status';
const membershipHost = 'subscription-core-api.moneylion.io';
const identityVerificationPath = '/verify/v6/idv';
const coreOnboardingStatePath = '/onboard/state';
const initiateLinkPath = '/v1/linking/initiate';
const onboardingEsignPath = '/v2/onboard/esign';
const signEsignPath = '/v1/onboard/esign/sign';
const walletAgreementPath = '/fund/generate-esign-doc';
const walletBankAccountsPath = '/v2/fund/bv-ach/accounts';
const firstCbplusFeeDatePath = '/onboard/cbp/first-fee-date';
const subscribeCbplusPath = '/onboard/cbp/subscribe/v3';

test('preview and no match skip the staging connection', async () => {
  for (const fixture of ['cbplus-membership', null]) {
    const result = await createLoanTestData({ description: 'sample' }, {
      catalog, classify: async () => fixture && { fixture },
      connect: async () => assert.fail('Staging connection opened'),
    });
    if (!fixture) {
      assert.equal(result.status, 'no_match');
      continue;
    }
    assert.equal(result.status, 'preview');
    assert.equal(result.fixture, fixture);
    assert.equal(result.operations.at(-1), 'verify-cbplus-membership');
  }
});

test('Laya selects the Lite fixture and the workflow stops after signup', async () => {
  const { requests, deps } = fixturesFor('lite');
  const description = 'Sign up a fresh account and stop after signup';
  const model = {
    async systemOne(prompt, questions) {
      assert.equal(prompt, description);
      assert.deepEqual(Object.keys(questions.fixture.criteria), ['lite', 'core', 'cbplus-membership', 'other']);
      return { answers: { fixture: { choice: 'lite', answer_confidence: 0.95 } } };
    },
  };
  const liteDeps = {
    ...deps,
    classify: (prompt) => chooseFixture(prompt, model),
    connect: async (fixture) => {
      assert.equal(fixture, 'lite');
      return deps.connect();
    },
  };
  const preview = await createLoanTestData({ description }, liteDeps);
  assert.deepEqual(preview, { status: 'preview', fixture: 'lite', operations: ['authorize-signup', 'create-account'] });
  assert.deepEqual(requests, []);

  const result = await createLoanTestData({ description, execute: true }, liteDeps);
  assert.deepEqual(result, { status: 'created', fixture: 'lite', email: result.email, userId: state.userId });
  assert.match(result.email, /@example\.test$/);
  assert.deepEqual(requests.map(({ host, method, path }) => [host, method, path]), [
    ['staging-auth-api.moneylion.io', 'POST', '/api/authorize'],
    ['staging-auth-api.moneylion.io', 'POST', '/api/sign-up'],
  ]);
  assert.deepEqual(requests[1].body, {
    email: result.email, password: 'Moneylion1!', confirmPassword: 'Moneylion1!', firstName: 'John', lastName: 'Smith',
  });
});

test('creates a fresh Core user and checks the persisted onboarding state', async () => {
  const { requests, deps } = fixturesFor();
  const description = 'Create a core onboarded user';
  const coreDeps = {
    ...deps,
    classify: (prompt) => chooseFixture(prompt, {
      async systemOne(input, questions) {
        assert.equal(input, description);
        if (questions.address) {
          return { answers: { address: { choice: 'default', answer_confidence: 0.95 } } };
        }
        assert.ok(questions.fixture.criteria.core);
        return { answers: { fixture: { choice: 'core', answer_confidence: 0.95 } } };
      },
    }),
    connect: async (fixture) => {
      assert.equal(fixture, 'core');
      return deps.connect();
    },
  };

  const result = await createLoanTestData({ description, execute: true }, coreDeps);
  assert.deepEqual(result, {
    status: 'created', fixture: 'core', coreOnboarded: true, email: result.email, userId: state.userId,
  });
  assert.deepEqual(requests.map(({ path }) => path), [
    '/api/authorize', '/api/sign-up', '/update/address', '/mfa/session/bypassNotificationOptions',
    '/mfa/', '/api/users/qa-user/initiate-phone-number-update', identityVerificationPath, coreOnboardingStatePath,
  ]);
  assert.deepEqual(requests[1].body, {
    email: result.email, password: 'Moneylion1!', confirmPassword: 'Moneylion1!',
    firstName: 'John', lastName: 'Smith', dob: '02-28-1975',
  });
  assert.match(requests.at(-2).body.ssn, /^\d{9}$/);
  assert.deepEqual(requests.at(-1), {
    host: 'staging-lifecycleapi.moneylion.io', path: coreOnboardingStatePath, method: 'POST',
    body: { userId: state.userId, source: 'mobileapi', appVersion: '7.154.0', productName: 'IDV' },
  });
});

test('reports a partial Core account when the onboarding state is incomplete', async () => {
  const { requests, deps } = fixturesFor('core', { finalState: { coreOnboarding: 'NEW_ONBOARDING' } });
  const result = await createLoanTestData({ description: 'Create a Core user', execute: true }, deps);

  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'verify-core-onboarding');
  assert.equal(result.userId, state.userId);
  assert.equal(requests.at(-1).path, coreOnboardingStatePath);
});

test('creates a Core user and confirms standalone CB+ membership through Subscription Platform', async () => {
  const { requests, deps } = fixturesFor('cbplus-membership');
  const description = 'Create a user with CB+ membership';
  const result = await createLoanTestData({ description, execute: true }, {
    ...deps,
    classify: (prompt) => chooseFixture(prompt, {
      async systemOne(input, questions) {
        assert.equal(input, description);
        if (questions.address) {
          return { answers: { address: { choice: 'default', answer_confidence: 0.95 } } };
        }
        assert.ok(questions.fixture.criteria['cbplus-membership']);
        return { answers: { fixture: { choice: 'cbplus-membership', answer_confidence: 0.95 } } };
      },
    }),
    connect: async (fixture) => {
      assert.equal(fixture, 'cbplus-membership');
      return deps.connect();
    },
  });

  assert.deepEqual(result, {
    status: 'created', fixture: 'cbplus-membership', coreOnboarded: true, membership: 'active',
    email: result.email, userId: state.userId,
  });
  const coreStateRead = requests.findIndex(({ path }) => path === coreOnboardingStatePath);
  assert.ok(coreStateRead > requests.findIndex(({ path }) => path === identityVerificationPath));
  assert.deepEqual(requests.slice(coreStateRead + 1).map(({ path, method }) => [method, path]), [
    ['GET', '/api/users/qa-user/client-id'],
    ['POST', initiateLinkPath],
    ['POST', '/plaid/publicToken/get'],
    ['POST', '/linking/plaid/login-success'],
    ['GET', '/status'],
    ['POST', walletAgreementPath],
    ['POST', walletBankAccountsPath],
    ['GET', firstCbplusFeeDatePath],
    ['POST', subscribeCbplusPath],
    ['GET', membershipStatusPath],
  ]);
  assert.equal(requests.at(-1).host, membershipHost);
});

test('reports a partial standalone CB+ fixture when membership is inactive', async () => {
  const { requests, deps } = fixturesFor('cbplus-membership', { finalState: { membershipStatus: 'CANCELED' } });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);

  assert.equal(result.status, 'failed');
  assert.equal(result.code, 'unexpected_state');
  assert.equal(result.operation, 'verify-cbplus-membership');
  assert.equal(result.userId, state.userId);
  assert.equal(result.completed.at(-1), 'subscribe-standalone-cbplus');
  assert.equal(requests.at(-1).path, membershipStatusPath);
});

test('an uncertain write stops the sequence and returns the known user', async () => {
  const { requests, deps } = fixturesFor('cbplus-membership', { failingPath: subscribeCbplusPath });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'subscribe-standalone-cbplus');
  assert.equal(result.userId, state.userId);
  assert.equal(requests.at(-1).path, subscribeCbplusPath);
});

test('an already cancelled execution stops before connecting to staging', async () => {
  const controller = new AbortController();
  controller.abort();
  const { requests, deps } = fixturesFor();
  let connections = 0;
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    ...deps,
    signal: controller.signal,
    async connect() {
      connections++;
      return deps.connect();
    },
  });

  assert.equal(result.status, 'failed');
  assert.equal(result.code, 'cancelled');
  assert.equal(result.operation, undefined);
  assert.deepEqual(result.completed, []);
  assert.equal(connections, 0);
  assert.deepEqual(requests, []);
});

test('passes cancellation to staging setup', async () => {
  const controller = new AbortController();
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    catalog,
    signal: controller.signal,
    classify: async () => ({ fixture: 'lite' }),
    async connect(fixture, { signal }) {
      assert.equal(fixture, 'lite');
      assert.equal(signal, controller.signal);
      controller.abort();
      signal.throwIfAborted();
    },
  });

  assert.equal(result.code, 'cancelled');
  assert.deepEqual(result.completed, []);
});

test('reports only the completed steps if cancellation occurs between operations', async () => {
  const controller = new AbortController();
  const { deps, requests } = fixturesFor('lite', {
    onRequest(path) {
      if (path === '/api/authorize') controller.abort();
    },
  });
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    ...deps, signal: controller.signal,
  });

  assert.equal(result.code, 'cancelled');
  assert.equal(result.operation, undefined);
  assert.deepEqual(result.completed, ['authorize-signup']);
  assert.deepEqual(requests.map(({ path }) => path), ['/api/authorize']);
});

test('does not start an operation if cancellation occurs at a checkpoint', async () => {
  const controller = new AbortController();
  const started = [];
  const operations = ['route-a', 'route-b'].map((id) => ({
    id, requires: [], run: async () => started.push(id),
  }));
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    catalog: { lite: { operations, terminalFact: 'route-a' } },
    signal: controller.signal,
    classify: async () => ({ fixture: 'lite' }),
    connect: async () => ({}),
    async decide() {
      controller.abort();
      return 'route-a';
    },
  });

  assert.equal(result.code, 'cancelled');
  assert.equal(result.operation, undefined);
  assert.deepEqual(result.completed, []);
  assert.deepEqual(started, []);
});

for (const [label, reason, code] of [
  ['a text cancellation', 'Cancel membership setup', 'cancelled'],
  ['a cancellation with an Error', new Error('Cancel membership setup'), 'cancelled'],
  ['a deadline', new DOMException('The deadline expired.', 'TimeoutError'), 'timeout'],
]) {
  test(label + ' during a staging write stops at that operation', async () => {
    const controller = new AbortController();
    let line;
    const trace = createTrace({ execute: true, write: (value) => { line = value; } });
    const { requests, deps } = fixturesFor('cbplus-membership', {
      async onRequest(path, signal) {
        if (path === subscribeCbplusPath) {
          const inFlight = setImmediate(undefined, { signal });
          controller.abort(reason);
          await inFlight;
        }
      },
    });
    const result = await createLoanTestData({ description: 'sample', execute: true }, {
      ...deps, signal: controller.signal, trace,
    });
    trace.finish(result.status, result.code);

    assert.equal(result.status, 'failed');
    assert.equal(result.code, code);
    assert.equal(result.operation, 'subscribe-standalone-cbplus');
    assert.equal(result.completed.at(-1), 'read-first-cbplus-fee-date');
    assert.equal(result.userId, state.userId);
    assert.equal(result.email, requests.find(({ path }) => path === '/api/sign-up').body.email);
    assert.equal(requests.at(-1).path, subscribeCbplusPath);
    const { spans } = JSON.parse(line);
    assert.deepEqual(spans.slice(-2).map(({ name, failureCategory }) => [name, failureCategory]), [
      ['workflow.operation', code], ['staging.http', code],
    ]);
  });
}

test('a workflow deadline during the final membership delay stops polling', async () => {
  const controller = new AbortController();
  const { requests, deps } = fixturesFor('cbplus-membership', {
    finalState: { membershipStatus: 'missing' },
    async pause(milliseconds, _, { signal }) {
      if (milliseconds === 2000) {
        const waiting = setImmediate(undefined, { signal });
        controller.abort(new DOMException('The workflow deadline expired.', 'TimeoutError'));
        await waiting;
      }
    },
  });
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    ...deps, signal: controller.signal,
  });

  assert.equal(result.status, 'failed');
  assert.equal(result.code, 'timeout');
  assert.equal(result.operation, 'verify-cbplus-membership');
  assert.equal(result.completed.at(-1), 'subscribe-standalone-cbplus');
  assert.equal(result.userId, state.userId);
  assert.equal(result.email, requests.find(({ path }) => path === '/api/sign-up').body.email);
  assert.equal(requests.filter(({ path }) => path === membershipStatusPath).length, 1);
  assert.equal(requests.at(-1).path, membershipStatusPath);
});

test('signs unsigned Core IDV agreements before retrying IDV', async () => {
  const { requests, deps } = fixturesFor('core', { unsignedIdvAttempts: 1 });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'created', JSON.stringify(result));
  const idv = requests.findIndex(({ path }) => path === identityVerificationPath);
  const recovery = requests.slice(idv, idv + 4);
  assert.deepEqual(recovery.map(({ path }) => path), [
    identityVerificationPath, onboardingEsignPath, signEsignPath, identityVerificationPath,
  ]);
  assert.deepEqual(recovery[1].body, { userId: state.userId, source: 'lifecycleapi', productName: 'IDV' });
  assert.deepEqual(recovery[2].body.documentIds, ['unsigned-core-doc']);
  assert.deepEqual(recovery[0].body, recovery[3].body);
});

test('stops after one attempt to recover unsigned Core IDV agreements', async () => {
  const { requests, deps } = fixturesFor('core', { unsignedIdvAttempts: 2 });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'complete-core-onboarding');
  assert.equal(requests.filter(({ path, body }) => path === onboardingEsignPath && body.productName === 'IDV').length, 1);
  assert.equal(requests.filter(({ path }) => path === identityVerificationPath).length, 2);
  assert.equal(requests.at(-1).path, identityVerificationPath);
});

test('stops without retrying an unconfirmed IDV write', async () => {
  const { requests, deps } = fixturesFor('core', { failingPath: identityVerificationPath });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'complete-core-onboarding');
  assert.equal(requests.filter(({ path }) => path === identityVerificationPath).length, 1);
  assert.equal(requests.at(-1).path, identityVerificationPath);
});

test('an uncertain signup returns its generated email and stops before the next operation', async () => {
  const { requests, deps } = fixturesFor('lite', { failingPath: '/api/sign-up' });
  const result = await createLoanTestData({ description: 'sample', execute: true }, deps);
  const signup = requests.at(-1);
  assert.equal(result.status, 'failed');
  assert.equal(result.operation, 'create-account');
  assert.equal(signup.path, '/api/sign-up');
  assert.equal(result.email, signup.body.email);
  assert.equal(result.userId, undefined);
});

test('rejected or uncertain Laya choices skip the staging connection', async () => {
  for (const [description, choice, confidence] of [
    ['Create a CBL06 account', 'other', 0.99],
    ['Create a Lite user', 'lite', 0.6],
    ['Create a Lite user', 'unknown', 0.99],
  ]) {
    const model = {
      async systemOne(prompt, questions) {
        assert.equal(prompt, description);
        assert.deepEqual(Object.keys(questions.fixture.criteria), ['lite', 'core', 'cbplus-membership', 'other']);
        return { answers: { fixture: { choice, answer_confidence: confidence } } };
      },
    };
    const result = await createLoanTestData({ description, execute: true }, {
      catalog, classify: (prompt) => chooseFixture(prompt, model),
      connect: async () => assert.fail('Staging connection opened'),
    });
    assert.equal(result.status, 'no_match', description);
  }
});

test('production targets stop before staging and production wording can describe staging', async () => {
  const deps = {
    catalog,
    classify: async () => ({ fixture: 'lite' }),
    connect: async () => assert.fail('Staging connection opened'),
  };
  for (const description of [
    'Create a Lite user in production',
    'Create a Lite user on the live MoneyLion app',
    'Create a Lite user. Use prod.',
  ]) {
    const result = await createLoanTestData({ description, execute: true }, deps);
    assert.deepEqual(result, { status: 'no_match', message: 'This tool only creates staging accounts.' }, description);
  }
  for (const description of [
    'Create a Lite user in non-production staging',
    'Create a Lite user in a production-like staging environment',
    'Create a Lite user in staging to reproduce a production issue',
    'Create a Lite user in staging, not in production',
  ]) {
    const result = await createLoanTestData({ description }, deps);
    assert.equal(result.status, 'preview', description);
    assert.equal(result.fixture, 'lite', description);
  }
});

test('each checkpoint restricts Laya to eligible operations and stops after an unclear choice', async () => {
  const writes = [];
  const choiceSets = [];
  function step(id, requires) {
    return { id, requires, run: async () => writes.push(id) };
  }
  const branching = [
    step('account', []),
    step('route-a', ['account']),
    step('route-b', ['account']),
    step('verify', ['route-b']),
  ];
  const result = await createLoanTestData({ description: 'sample', execute: true }, {
    catalog: { sample: { operations: branching, terminalFact: 'verify' } },
    classify: async () => ({ fixture: 'sample' }),
    connect: async () => ({}),
    decide: (checkpoint) => chooseOperation(checkpoint, {
      async systemOne(state, questions) {
        assert.equal(state.goal, 'sample');
        assert.ok(state.confirmed.includes('account'));
        choiceSets.push(Object.keys(questions.next.criteria).filter((id) => id !== 'unsupported'));
        return {
          answers: { next: choiceSets.length === 1
            ? { choice: 'route-b', answer_confidence: 0.9 }
            : { choice: 'verify', answer_confidence: 0.6 } },
        };
      },
    }),
  });
  assert.deepEqual(choiceSets, [['route-a', 'route-b'], ['route-a', 'verify']]);
  assert.deepEqual(writes, ['account', 'route-b']);
  assert.equal(result.code, 'ambiguous_checkpoint');
});

test('a staging trace correlates decisions and HTTP attempts without account data', async () => {
  let line;
  const trace = createTrace({ execute: true, write: (value) => { line = value; } });
  const model = {
    async systemOne(_, questions) {
      if (questions.address) {
        return { answers: {
          address: { choice: 'default', answer_confidence: 0.86, probabilities: { default: 0.86, texas: 0.03, other: 0.11 } },
        }, usage: { input_tokens: 19 } };
      }
      return { answers: { fixture: { choice: 'cbplus-membership', answer_confidence: 0.9 } } };
    },
  };
  const { deps } = fixturesFor('cbplus-membership', { failingPath: subscribeCbplusPath });
  const result = await createLoanTestData({
    description: 'Create a Core-onboarded user with standalone CB+ membership private-note', execute: true,
  }, { ...deps, trace, classify: (description) => chooseFixture(description, model, trace) });
  trace.finish(result.status, result.code);
  const record = JSON.parse(line);
  assert.equal(record.traceId, trace.traceId);
  assert.equal(record.status, 'failed');
  const address = record.spans.find((span) => span.checkpoint === 'address');
  assert.equal(address.scores.default, 0.86);
  assert.equal(address.threshold, 0.5);
  assert.equal(address.outcome, 'accepted');
  const signUp = record.spans.find((span) => span.name === 'staging.http' && span.operation === 'create-account');
  assert.equal(signUp.status, 200);
  assert.equal(record.spans.at(-1).failureCategory, 'request_failed');
  for (const privateValue of ['private-note', 'qa-user', 'qa-bank', 'example.test', 'https://', 'password']) {
    assert.ok(!line.includes(privateValue), privateValue);
  }
});

test('a failed final-state check preserves the successful HTTP result', async () => {
  let line;
  const trace = createTrace({ execute: true, write: (value) => { line = value; } });
  const { deps } = fixturesFor('core', { finalState: { coreOnboarding: 'NEW_ONBOARDING' } });
  const result = await createLoanTestData({ description: 'sample', execute: true }, { ...deps, trace });
  trace.finish(result.status, result.code);
  const { spans, failureCategory } = JSON.parse(line);
  assert.equal(failureCategory, 'unexpected_state');
  const [operation, request] = spans.slice(-2);
  assert.equal(operation.operation, 'verify-core-onboarding');
  assert.equal(operation.outcome, 'failed');
  assert.equal(request.name, 'staging.http');
  assert.equal(request.status, 200);
  assert.equal(request.outcome, 'passed');
});

function fixturesFor(fixture = 'core', {
  failingPath, unsignedIdvAttempts = 0, finalState = {}, onRequest, pause = async () => {},
} = {}) {
  const requests = [];
  const walletFundId = 123456;
  let firstFeeDate;
  let payDate1;
  const responses = {
    '/api/authorize': {},
    [initiateLinkPath]: {},
    '/api/sign-up': { userId: state.userId },
    '/api/users/qa-user/client-id': { clientId: state.clientId },
    '/update/address': { status: 'UPDATE_SUCCESS' },
    '/mfa/session/bypassNotificationOptions': { mfaSessionId: 'mfa-session' },
    '/mfa/': { mfaId: 'mfa-challenge' },
    '/api/users/qa-user/initiate-phone-number-update': { code: '1', status: 'PASSED' },
    [identityVerificationPath]: { status: 'ONBOARD_SUCCESS', idvStatus: 'PASSED', kbaPending: false },
    '/plaid/publicToken/get': { publicToken: 'public-sandbox-fake' },
    '/status': { banks: [{ id: state.bankId, status: 'COMPLETE' }] },
    [signEsignPath]: { statusMessage: 'OK' },
  };
  const fixtures = {
    phone: '2025550100', verificationCode: '1234',
    emailDomain: 'example.test', authClientId: 'dev-client', bvKey: 'key', bvSecret: 'secret',
  };
  const request = stagingTransport(fixtures, async (url, options) => {
    const body = options.body && JSON.parse(options.body);
    requests.push({ path: url.pathname, method: options.method, body, host: url.hostname });
    await onRequest?.(url.pathname, options.signal);
    if (url.pathname === failingPath) throw new Error('network timeout');
    if (url.pathname === '/linking/plaid/login-success') {
      const initiateLink = requests.find(({ path }) => path === initiateLinkPath);
      assert.deepEqual(initiateLink.body, {
        userId: body.userId, source: body.source, institutionProviderIds: [body.institutionProviderId],
        bvMainSession: body.bvMainSession, bvSubSession: body.bvSubSession,
      });
      return Response.json({ bankId: state.bankId });
    }
    if (url.pathname === onboardingEsignPath && body.productName === 'IDV') {
      return Response.json({
        statusMessage: 'OK',
        mandatoryEsignDocuments: [
          { documentId: 'signed-core-doc', esigned: true },
          { documentId: 'unsigned-core-doc', esigned: false },
        ],
      });
    }
    if (url.pathname === identityVerificationPath && unsignedIdvAttempts > 0) {
      unsignedIdvAttempts--;
      return Response.json({ status: 'ERR_IDV_AGREEMENTS_NOT_SIGNED' });
    }
    if (url.pathname === coreOnboardingStatePath && body.productName === 'IDV') {
      return Response.json({ status: 'STATE_SUCCESS', stateName: finalState.coreOnboarding ?? 'ONBOARDED' });
    }
    if (url.pathname === walletAgreementPath) {
      const bankLink = requests.find(({ path }) => path === initiateLinkPath);
      assert.equal(options.headers['Api-Version'], '3');
      assert.deepEqual(body, {
        userId: state.userId, bankId: state.bankId, institutionId: bankLink.body.institutionProviderIds[0],
      });
      return Response.json({ funds: [
        { bankId: body.bankId, accountType: 'S', accountId: 'qa-savings' },
        {
          bankId: body.bankId, accountType: 'C', accountId: state.bankAccountId,
          productAuthorizationEsign: [{ product: 'WALLET', documentId: 'wallet-agreement' }],
        },
      ] });
    }
    if (url.pathname === walletBankAccountsPath) {
      assert.ok(options.headers['x-request-id']);
      assert.deepEqual(body, {
        userId: state.userId, bankId: state.bankId,
        accountIds: [state.bankAccountId], documentIds: ['wallet-agreement'],
      });
      return Response.json({ funds: [{ id: walletFundId }] });
    }
    if (url.pathname === firstCbplusFeeDatePath) {
      const query = url.searchParams;
      assert.equal(query.get('userId'), state.userId);
      assert.equal(query.get('payFrequency'), 'Weekly');
      assert.equal(query.get('payFrequencyType'), 'sameDayOfWeek');
      payDate1 = query.get('payDate1');
      assert.match(payDate1, /^\d{4}-\d{2}-\d{2}$/);
      const feeDate = new Date(payDate1 + 'T05:00:00.000Z');
      feeDate.setUTCDate(feeDate.getUTCDate() + 7);
      firstFeeDate = feeDate.toISOString();
      return Response.json({ firstFeeDate });
    }
    if (url.pathname === subscribeCbplusPath) {
      assert.equal(url.hostname, 'staging-subscriptionapi.moneylion.io');
      assert.equal(body.userId, state.userId);
      assert.equal(body.entryPoint, 'STANDALONE');
      assert.equal(body.fundId, String(walletFundId));
      assert.equal(body.payDate1.slice(0, 10), payDate1);
      assert.equal(body.firstFeeDate, firstFeeDate);
      assert.equal(body.payFrequency, 'Weekly');
      assert.equal(body.payFrequencyType, 'sameDayOfWeek');
      return Response.json({ status: 'SUCCESS' });
    }
    if (url.pathname === membershipStatusPath) {
      if (finalState.membershipStatus === 'missing') {
        return Response.json({ errorCode: 'ERR_SUBSCRIPTION_NOT_FOUND' }, { status: 404 });
      }
      return Response.json({ planCode: 'CB-Plus', status: finalState.membershipStatus ?? 'ACTIVE' });
    }
    assert.ok(Object.hasOwn(responses, url.pathname), 'Unexpected endpoint ' + url.pathname);
    return Response.json(responses[url.pathname]);
  });
  return {
    requests,
    deps: {
      catalog, classify: async () => ({ fixture }),
      connect: async () => ({ request, fixtures, pause }),
    },
  };
}
