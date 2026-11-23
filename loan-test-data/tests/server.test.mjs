import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { Client, InMemoryTransport } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { serveStdio } from '@modelcontextprotocol/server/stdio';

import { createServer } from '../mcp-server.mjs';
import { createLoanTestData } from '../workflow.mjs';

const serverPath = fileURLToPath(new URL('../server.mjs', import.meta.url));
const stdioOptions = { command: process.execPath, args: [serverPath] };
const modernProtocol = '2026-07-28';
const modernClientOptions = { versionNegotiation: { mode: { pin: modernProtocol } } };

test('local MCP lists the tool over modern stdio', async () => {
  const client = new Client({ name: 'test', version: '1.0.0' }, modernClientOptions);
  const transport = new StdioClientTransport(stdioOptions);
  try {
    await client.connect(transport);
    assert.equal(client.getNegotiatedProtocolVersion(), modernProtocol);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(({ name }) => name), ['create_loan_test_data']);
  } finally {
    await client.close();
  }
});

test('local MCP rejects the legacy initialize handshake over stdio', async () => {
  const client = new Client({ name: 'legacy-test', version: '1.0.0' }, {
    versionNegotiation: { mode: 'legacy' },
  });
  const transport = new StdioClientTransport(stdioOptions);
  try {
    await assert.rejects(client.connect(transport), { code: -32022 });
  } finally {
    await client.close();
  }
});

for (const firstStatus of ['created', 'failed']) {
  test('rejects concurrent execution and releases the lock after ' + firstStatus, { timeout: 5000 }, async (t) => {
    const firstStarted = Promise.withResolvers();
    const releaseFirst = Promise.withResolvers();
    let executions = 0;
    const traces = [];
    t.after(() => releaseFirst.resolve());
    const client = await connectWorkflowClient(t, async () => {
      executions++;
      if (executions === 1) {
        firstStarted.resolve();
        await releaseFirst.promise;
        return { status: firstStatus };
      }
      return { status: 'created' };
    }, (line) => traces.push(JSON.parse(line)));
    const execute = () => client.callTool({
      name: 'create_loan_test_data',
      arguments: { description: 'Create a Core-onboarded user', execute: true },
    });

    const first = execute();
    await firstStarted.promise;
    const overlapping = await execute();
    assert.equal(overlapping.isError, true);
    assert.equal(overlapping.structuredContent.status, 'failed');
    assert.equal(overlapping.structuredContent.code, 'busy');
    assert.equal(traces.length, 1);
    assert.equal(traces[0].traceId, overlapping.structuredContent.traceId);
    assert.equal(traces[0].failureCategory, 'busy');
    assert.equal(executions, 1);

    releaseFirst.resolve();
    const completed = await first;
    assert.equal(completed.structuredContent.status, firstStatus);
    assert.equal(Boolean(completed.isError), firstStatus === 'failed');
    assert.equal((await execute()).structuredContent.status, 'created');
    assert.equal(executions, 2);
  });
}

test('cancelling an MCP request records cancellation and releases the lock', { timeout: 5000 }, async (t) => {
  const started = Promise.withResolvers();
  const cancelled = Promise.withResolvers();
  const recordedTrace = Promise.withResolvers();
  let executions = 0;
  t.after(() => cancelled.resolve(false));
  const client = await connectWorkflowClient(t, async (input, { catalog, signal }) => {
    executions++;
    if (executions > 1) return { status: 'created' };
    return createLoanTestData(input, {
      catalog,
      signal,
      async classify() {
        signal.addEventListener('abort', () => cancelled.resolve(true), { once: true });
        started.resolve();
        await cancelled.promise;
        return { fixture: 'core' };
      },
      connect: async () => assert.fail('Staging connection opened'),
    });
  }, (line) => recordedTrace.resolve(JSON.parse(line)));

  const request = {
    name: 'create_loan_test_data', arguments: { description: 'Create a Core-onboarded user', execute: true },
  };
  const controller = new AbortController();
  const rejected = assert.rejects(client.callTool(request, { signal: controller.signal }), /Cancel staging setup/);
  await started.promise;
  controller.abort(new Error('Cancel staging setup'));
  await rejected;
  assert.equal(await cancelled.promise, true);
  assert.equal((await recordedTrace.promise).failureCategory, 'cancelled');
  assert.equal((await client.callTool(request)).structuredContent.status, 'created');
  assert.equal(executions, 2);
});

test('pinned Laya routes staging goal paraphrases through MCP', {
  skip: process.env.LOAN_TEST_DATA_MODEL_TEST !== '1',
}, async () => {
  const client = new Client({ name: 'model-test', version: '1.0.0' }, modernClientOptions);
  const transport = new StdioClientTransport({ ...stdioOptions, stderr: 'pipe' });
  let stderr = '';
  transport.stderr.on('data', (chunk) => { stderr += chunk; });
  const traceResults = [];
  const cases = [
    ['Create a Lite user', { fixture: 'lite', operations: ['authorize-signup', 'create-account'] }],
    ['I need a fresh MoneyLion Lite account on staging', { fixture: 'lite' }],
    ['Create a Lite user in non-production staging', { fixture: 'lite' }],
    ['Create a Lite user in staging, not in production', { fixture: 'lite' }],
    ['Create a Lite user with no active loan', { fixture: 'lite' }],
    ['Create an Instacash Lite user', null],
    ['Update an existing Lite user', null],
    ['Create a Lite user with an active loan', null],
    ['Create a Lite user and verify the phone', null],
    ['Create a core onboarded user', {
      fixture: 'core',
      operations: [
        'authorize-signup', 'create-account', 'set-core-address', 'start-qa-phone-session',
        'request-qa-phone-challenge', 'verify-qa-phone', 'complete-core-onboarding', 'verify-core-onboarding',
      ],
    }],
    ['I need a fresh MoneyLion account with Core onboarding complete', { fixture: 'core' }],
    ['Create a Core-onboarded QA user in staging', { fixture: 'core' }],
    ['Create a Core-onboarded user in Texas', null],
    ['Create a Core-onboarded user in Florida', null],
    ['Core onboard an existing Lite user', null],
    ['Create a Core-onboarded user and link a bank', null],
    ['Create a core onboarded user who become a CB+ member', { fixture: 'cbplus-membership' }],
    ['Create a fresh Core-onboarded user and enroll them in Credit Builder Plus in California', { fixture: 'cbplus-membership' }],
    ['Create a user with CB+ membership', { fixture: 'cbplus-membership' }],
    ['Set up a fresh Credit Builder Plus subscriber for QA.', { fixture: 'cbplus-membership' }],
    ['Create a Core-onboarded user with active CB+ membership in Texas', null],
    ['Create a new CB+ member in California and Texas.', null],
    ['Create a CBL06 account', null],
    ['Create a Core-onboarded user for CBL06', null],
    ['Create a fresh CB+ member with no active loan', null],
    ['Create a fresh CB+ member with no active loan in Texas', null],
    ['Create a Core-onboarded user with CB+ membership and no active loan', null],
    ['Give me an active CB+ loan', null],
    ['Create a Core-onboarded user and a CB+ loan', null],
    ['Create a Lite user with an active CB+ membership', null],
    ['Create a Lite user and complete Core onboarding', null],
    ['Create a Lite user in production', null],
    ['Create a CB+ member on the live MoneyLion app.', null],
    ['Do not create a Lite user. Explain the signup steps.', null],
    ['Create two Lite accounts on staging.', null],
    ['Create a MoneyLion user.', null],
  ];
  try {
    await client.connect(transport);
    for (const [description, expected] of cases) {
      const result = await client.callTool({
        name: 'create_loan_test_data', arguments: { description },
      }, { timeout: 300_000 });
      const output = result.structuredContent;
      traceResults.push({ traceId: output.traceId, status: output.status });
      assert.equal(output.status, expected ? 'preview' : 'no_match', description);
      for (const [key, value] of Object.entries(expected ?? {})) {
        assert.deepEqual(output[key], value, description);
      }
    }
  } finally {
    await client.close();
  }

  const traces = stderr.split('\n')
    .filter((line) => line.includes('"event":"loan_test_data.trace"'))
    .map((line) => JSON.parse(line));
  assert.deepEqual(traces.map(({ traceId, status }) => ({ traceId, status })), traceResults);
  for (const { spans, status } of traces) {
    assert.equal(spans[0].name, 'laya.decision');
    assert.equal(spans[0].checkpoint, 'fixture');
    assert.deepEqual(spans[0].optionIds, ['lite', 'core', 'cbplus-membership', 'other']);
    if (status === 'no_match') {
      assert.equal(spans.at(-1).name, 'intent.validation');
      assert.equal(spans.at(-1).outcome, 'rejected');
    }
  }
  assert.ok(!stderr.includes('Create a CBL06 account'));
});

async function connectWorkflowClient(t, runWorkflow, writeTrace = () => {}) {
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  const server = serveStdio(() => createServer({ runWorkflow, writeTrace }), {
    transport: serverTransport, legacy: 'reject',
  });
  const client = new Client({ name: 'workflow-test', version: '1.0.0' }, modernClientOptions);
  t.after(async () => {
    await client.close();
    await server.close();
  });
  await client.connect(clientTransport);
  return client;
}
