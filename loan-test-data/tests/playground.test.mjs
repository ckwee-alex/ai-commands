import assert from 'node:assert/strict';
import { once } from 'node:events';
import { request } from 'node:http';
import { json } from 'node:stream/consumers';
import { test } from 'node:test';

import { createPlaygroundServer } from '../playground.mjs';

test('the playground accepts its own browser requests when Origin is unavailable', async (t) => {
  const server = createPlaygroundServer({
    load: async () => ({
      systemOne: async () => ({
        answers: { decision: { choice: 'Texas', probabilities: { Texas: 0.9, California: 0.1 }, answer_confidence: 0.9 } },
        usage: { input_tokens: 20 },
      }),
    }),
  });
  server.listen(0, '127.0.0.1');
  t.after(() => new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve())));
  await once(server, 'listening');

  const origin = 'http://127.0.0.1:' + server.address().port;
  const page = await fetch(origin);
  assert.equal(page.status, 200);
  assert.equal(page.headers.get('cache-control'), 'no-store');
  const token = (await page.text()).match(/name="playground-token" content="([a-f0-9]+)"/)?.[1];
  assert.ok(token);

  const body = JSON.stringify({ state: 'Texas', instructions: 'Pick the address.', choices: ['California', 'Texas'] });
  const decide = (headers) => fetch(origin + '/decision', { method: 'POST', headers, body });

  for (const headers of [{ Origin: 'null' }, {}]) {
    const decision = await decide({ ...headers, 'Content-Type': 'application/json; charset=utf-8', 'X-Playground-Token': token });
    assert.equal(decision.status, 200);
    assert.equal((await decision.json()).pick, 'Texas');
  }

  const direct = await decide({ Origin: origin, 'Content-Type': 'application/json' });
  assert.equal(direct.status, 200);
  assert.equal((await direct.json()).pick, 'Texas');

  const missingToken = await decide({ Origin: 'null', 'Content-Type': 'application/json' });
  assert.equal(missingToken.status, 403);

  const otherOrigin = await decide({ Origin: 'https://other.test', 'Content-Type': 'application/json', 'X-Playground-Token': token });
  assert.equal(otherOrigin.status, 403);

  const wrongType = await decide({ Origin: origin, 'Content-Type': 'text/plain' });
  assert.equal(wrongType.status, 415);
});

test('the playground decodes split UTF-8 at the byte limit', { timeout: 5000 }, async (t) => {
  const server = createPlaygroundServer({
    load: async () => ({
      systemOne: async (state) => ({
        answers: { decision: { choice: state, probabilities: { [state]: 0.9, Texas: 0.1 }, answer_confidence: 0.9 } },
        usage: { input_tokens: 20 },
      }),
    }),
  });
  server.listen(0, '127.0.0.1');
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
    server.closeAllConnections();
  }));
  await once(server, 'listening');

  const origin = 'http://127.0.0.1:' + server.address().port;
  const url = origin + '/decision';
  const headers = { Origin: origin, 'Content-Type': 'application/json' };
  const body = Buffer.alloc(4096, ' ');
  body.write(JSON.stringify({ state: 'México', instructions: 'Pick the address.', choices: ['México', 'Texas'] }));
  const splitAt = body.indexOf(Buffer.from('é')) + 1;
  const firstChunk = Promise.withResolvers();
  server.prependOnceListener('request', (incoming) => incoming.once('data', firstChunk.resolve));

  const client = request(url, { method: 'POST', headers });
  const replied = once(client, 'response');
  const firstPart = body.subarray(0, splitAt);
  client.write(firstPart);
  assert.deepEqual(await Promise.race([firstChunk.promise, replied]), firstPart);
  client.end(body.subarray(splitAt));

  const [response] = await replied;
  assert.equal(response.statusCode, 200);
  assert.equal((await json(response)).pick, 'México');

  const tooLarge = Buffer.concat([body, Buffer.from(' ')]);
  assert.equal((await fetch(url, { method: 'POST', headers, body: tooLarge })).status, 413);
});
