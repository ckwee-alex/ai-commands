import assert from 'node:assert/strict';
import { once } from 'node:events';
import { test } from 'node:test';
import { createPlaygroundServer } from './playground.mjs';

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
