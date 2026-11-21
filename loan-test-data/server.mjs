import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';
import { chooseAddress, chooseOperation, createLoanTestData } from './workflow.mjs';
import { catalog } from './catalog.mjs';
import { connectStaging } from './staging.mjs';

import { createTrace } from './telemetry.mjs';
import { loadModel } from './laya-model.mjs';

let executing = false;

const localModel = {
  async systemOne(...args) {
    return (await loadModel()).systemOne(...args);
  },
};

const server = new McpServer({ name: 'loan-test-data', version: '1.0.0' });
server.registerTool('create_loan_test_data', {
  description: 'Preview or create a fresh CBL06 staging account with an active CB+ membership and no active loan. Supports the default California address and a Texas address. Set execute to true only when the user asks to create the account.',
  inputSchema: z.object({
    description: z.string().trim().min(1).max(500),
    execute: z.boolean().default(false),
  }).strict(),
}, async (input, { signal }) => {
  const trace = createTrace(input);
  if (input.execute && executing) {
    trace.finish('failed', 'busy');
    const result = { status: 'failed', code: 'busy', message: 'A staging account is already being created.', traceId: trace.traceId };
    return { structuredContent: result, content: [{ type: 'text', text: result.message }], isError: true };
  }
  if (input.execute) executing = true;
  try {
    const result = await createLoanTestData(input, {
      catalog,
      classify: (description) => chooseAddress(description, localModel, trace),
      decide: (checkpoint) => chooseOperation(checkpoint, localModel, trace),
      connect: connectStaging,
      signal,
      trace,
    });
    trace.finish(result.status, result.code);
    result.traceId = trace.traceId;
    return {
      structuredContent: result,
      content: [{ type: 'text', text: JSON.stringify(result) }],
      ...(result.status === 'failed' && { isError: true }),
    };
  } finally {
    if (input.execute) executing = false;
  }
});

await server.connect(new StdioServerTransport());
