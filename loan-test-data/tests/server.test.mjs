import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js';

import { createServer } from '../mcp-server.mjs';

const serverPath = fileURLToPath(new URL('../server.mjs', import.meta.url));

test('local MCP lists the tool and rejects CBL06 requests over stdio', async () => {
  const client = new Client({ name: 'test', version: '1.0.0' });
  const transport = new StdioClientTransport({
    command: process.execPath, stderr: 'pipe',
    args: [serverPath],
  });
  let stderr = '';
  transport.stderr.on('data', (chunk) => { stderr += chunk; });
  const traceIds = [];
  try {
    await client.connect(transport);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(({ name }) => name), ['create_loan_test_data']);
    for (const description of [
      'Create a CBL06 account',
      'Create a fresh CB+ member with no active loan',
      'Create a fresh CB+ member with no active loan in Texas',
    ]) {
      const result = await client.callTool({ name: 'create_loan_test_data', arguments: { description } });
      assert.equal(result.structuredContent.status, 'no_match', description);
      traceIds.push(result.structuredContent.traceId);
    }
  } finally {
    await client.close();
  }

  const traces = stderr.trim().split('\n').map((line) => JSON.parse(line));
  assert.deepEqual(traces.map(({ traceId }) => traceId), traceIds);
  for (const trace of traces) {
    assert.equal(trace.status, 'no_match');
    assert.equal(trace.spans[0].name, 'intent.validation');
  }
  assert.ok(!stderr.includes('Create a CBL06 account'));
});

for (const firstStatus of ['created', 'failed']) {
  test('rejects concurrent execution and releases the lock after ' + firstStatus, { timeout: 5000 }, async (t) => {
    const firstStarted = Promise.withResolvers();
    const releaseFirst = Promise.withResolvers();
    let executions = 0;
    const traces = [];
    const server = createServer({
      writeTrace: (line) => traces.push(JSON.parse(line)),
      async runWorkflow() {
        executions++;
        if (executions === 1) {
          firstStarted.resolve();
          await releaseFirst.promise;
          return { status: firstStatus };
        }
        return { status: 'created' };
      },
    });
    const client = new Client({ name: 'concurrency-test', version: '1.0.0' });
    const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
    t.after(async () => {
      releaseFirst.resolve();
      await client.close();
      await server.close();
    });
    await server.connect(serverTransport);
    await client.connect(clientTransport);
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

test('pinned Laya routes staging goal paraphrases through MCP', {
  skip: process.env.LOAN_TEST_DATA_MODEL_TEST !== '1',
}, async () => {
  const client = new Client({ name: 'model-test', version: '1.0.0' });
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [serverPath],
  });
  const cases = [
    ['Create a Lite user', { fixture: 'lite', operations: ['authorize-signup', 'create-account'] }],
    ['I need a fresh MoneyLion Lite account on staging', { fixture: 'lite' }],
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
    ['Create a Core-onboarded user with active CB+ membership in Texas', null],
    ['Create a Core-onboarded user and a CB+ loan', null],
  ];
  try {
    await client.connect(transport);
    for (const [description, expected] of cases) {
      const result = await client.callTool({
        name: 'create_loan_test_data', arguments: { description },
      }, undefined, { timeout: 300_000 });
      const output = result.structuredContent;
      assert.equal(output.status, expected ? 'preview' : 'no_match', description);
      for (const [key, value] of Object.entries(expected ?? {})) {
        assert.deepEqual(output[key], value, description);
      }
    }
  } finally {
    await client.close();
  }
});
