import { McpServer } from '@modelcontextprotocol/server';
import { z } from 'zod';

import { catalog } from './catalog.mjs';
import { loadModel } from './laya-model.mjs';
import { connectStaging } from './staging.mjs';
import { createTrace } from './telemetry.mjs';
import { chooseFixture, chooseOperation, createLoanTestData } from './workflow.mjs';

const localModel = {
  async systemOne(...args) {
    return (await loadModel()).systemOne(...args);
  },
};

export function createServer({ runWorkflow = createLoanTestData, writeTrace } = {}) {
  const server = new McpServer({ name: 'loan-test-data', version: '1.0.0' });
  let executing = false;

  server.registerTool('create_loan_test_data', {
    description: 'Preview or create a fresh staging account. Supports MoneyLion Lite signup and Core onboarding with optional standalone CB+ membership. Core uses the California QA address. Set execute to true only when the user asks to create the account.',
    inputSchema: z.object({
      description: z.string().trim().min(1).max(500),
      execute: z.boolean().default(false),
    }).strict(),
  }, async (input, { mcpReq: { signal } }) => {
    const trace = createTrace({ execute: input.execute, write: writeTrace });
    if (input.execute && executing) {
      const result = {
        status: 'failed', code: 'busy', message: 'A staging account is already being created.', traceId: trace.traceId,
      };
      trace.finish(result.status, result.code);
      return { structuredContent: result, content: [{ type: 'text', text: result.message }], isError: true };
    }
    if (input.execute) executing = true;
    try {
      const result = await runWorkflow(input, {
        catalog,
        classify: (description) => chooseFixture(description, localModel, trace),
        decide: (checkpoint) => chooseOperation(checkpoint, localModel, trace),
        connect: connectStaging,
        signal,
        trace,
      });
      trace.finish(result.status, result.code);
      const tracedResult = { ...result, traceId: trace.traceId };
      return {
        structuredContent: tracedResult,
        content: [{ type: 'text', text: JSON.stringify(tracedResult) }],
        ...(result.status === 'failed' && { isError: true }),
      };
    } finally {
      if (input.execute) executing = false;
    }
  });

  return server;
}
