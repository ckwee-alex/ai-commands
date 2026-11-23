import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';

import { createServer } from './mcp-server.mjs';

const server = createServer();
await server.connect(new StdioServerTransport());
