import { serveStdio } from '@modelcontextprotocol/server/stdio';

import { createServer } from './mcp-server.mjs';

serveStdio(() => createServer(), { legacy: 'reject' });
