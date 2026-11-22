import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js';

import { createServer } from '../mcp-server.mjs';

const serverPath = fileURLToPath(new URL('../server.mjs', import.meta.url));

test('local MCP lists the tool and rejects an unsupported goal over stdio', async () => {
  const client = new Client({ name: 'test', version: '1.0.0' });
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [serverPath],
  });
  try {
    await client.connect(transport);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(({ name }) => name), ['create_loan_test_data']);
    const result = await client.callTool({ name: 'create_loan_test_data', arguments: {
      description: 'Update an existing CB+ member with no active loan to Texas',
    } });
    assert.equal(result.structuredContent.status, 'no_match');
  } finally {
    await client.close();
  }
});

for (const firstStatus of ['created', 'failed']) {
  test('rejects concurrent execution and releases the lock after ' + firstStatus, { timeout: 5000 }, async (t) => {
    const firstStarted = Promise.withResolvers();
    const releaseFirst = Promise.withResolvers();
    let executions = 0;
    const server = createServer({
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
      arguments: { description: 'Create a fresh CB+ member with no active loan', execute: true },
    });

    const first = execute();
    await firstStarted.promise;
    const overlapping = await execute();
    assert.equal(overlapping.isError, true);
    assert.equal(overlapping.structuredContent.status, 'failed');
    assert.equal(overlapping.structuredContent.code, 'busy');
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
