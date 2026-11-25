import assert from 'node:assert/strict';
import { once } from 'node:events';
import { request } from 'node:http';
import { json } from 'node:stream/consumers';
import { test } from 'node:test';

import { createPlaygroundServer } from '../playground.mjs';

const decisionResult = {
  answers: { decision: { choice: 'Texas', probabilities: { Texas: 0.9, California: 0.1 }, answer_confidence: 0.9 } },
  usage: { input_tokens: 20 },
};
const input = { state: 'Texas applicant', instructions: 'Pick the address.', choices: ['California', 'Texas'] };

async function startPlayground(t, load) {
  const server = createPlaygroundServer({ load });
  server.listen(0, '127.0.0.1');
  t.after(() => new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve())));
  await once(server, 'listening');
  return 'http://127.0.0.1:' + server.address().port;
}

function submitDecision(origin, options = {}) {
  return fetch(origin + '/decision', {
    method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...input, ...options }),
  });
}

test('the playground checks the page token for local previews and requests without an origin', async (t) => {
  const origin = await startPlayground(t, async () => ({ systemOne: async () => decisionResult }));
  const page = await fetch(origin);
  assert.equal(page.status, 200);
  assert.equal(page.headers.get('cache-control'), 'no-store');
  const token = (await page.text()).match(/name="playground-token" content="([a-f0-9]+)"/)?.[1];
  assert.ok(token);

  const body = JSON.stringify(input);
  const decide = (headers) => fetch(origin + '/decision', { method: 'POST', headers, body });
  const previewOrigins = [
    'http://workspace.preview.localhost:8181',
    'http://localhost:8181',
    'http://127.0.0.2:8181',
    'https://[::1]:8181',
  ];
  const tokenRequiredHeaders = [...previewOrigins.map((Origin) => ({ Origin })), { Origin: 'null' }, {}];

  for (const headers of tokenRequiredHeaders) {
    const decision = await decide({ ...headers, 'Content-Type': 'application/json; charset=utf-8', 'X-Playground-Token': token });
    assert.equal(decision.status, 200, headers.Origin);
    assert.equal((await decision.json()).pick, 'Texas');
  }

  const direct = await decide({ Origin: origin, 'Content-Type': 'application/json' });
  assert.equal(direct.status, 200);
  assert.equal((await direct.json()).pick, 'Texas');

  for (const headers of tokenRequiredHeaders) {
    const missingToken = await decide({ ...headers, 'Content-Type': 'application/json' });
    assert.equal(missingToken.status, 403, headers.Origin ?? 'Missing Origin');
  }

  for (const requestOrigin of ['https://other.test', 'http://workspace.preview.localhost.example.test:8181']) {
    const otherOrigin = await decide({ Origin: requestOrigin, 'Content-Type': 'application/json', 'X-Playground-Token': token });
    assert.equal(otherOrigin.status, 403, requestOrigin);
  }

  const wrongType = await decide({ Origin: origin, 'Content-Type': 'text/plain' });
  assert.equal(wrongType.status, 415);
});

test('telemetry tracks the current stage and keeps a redacted result', async (t) => {
  const loadStarted = Promise.withResolvers();
  const load = Promise.withResolvers();
  const decisionStarted = Promise.withResolvers();
  const decision = Promise.withResolvers();
  const model = { systemOne() { decisionStarted.resolve(); return decision.promise; } };
  const origin = await startPlayground(t, () => {
    loadStarted.resolve();
    return load.promise;
  });
  const getTelemetry = async () => {
    const response = await fetch(origin + '/telemetry');
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    return response.json();
  };
  assert.deepEqual(await getTelemetry(), { active: null, traces: [] });
  assert.equal((await submitDecision(origin, { threshold: 1.1 })).status, 400);
  assert.deepEqual(await getTelemetry(), { active: null, traces: [] });

  const pending = submitDecision(origin, { threshold: 0.95 });
  try {
    await Promise.race([loadStarted.promise, pending]);
    const loading = await getTelemetry();
    assert.equal(loading.active.stage, 'load');
    assert.deepEqual(loading.traces, []);
    assert.equal((await submitDecision(origin)).status, 409);

    load.resolve(model);
    await Promise.race([decisionStarted.promise, pending]);
    assert.deepEqual(await getTelemetry(), { active: { traceId: loading.active.traceId, stage: 'decision' }, traces: [] });

    decision.resolve(decisionResult);
    const response = await pending;
    assert.equal(response.status, 200);
    const result = await response.json();
    assert.equal(result.result, 'abstained');
    const { active, traces } = await getTelemetry();
    assert.equal(active, null);
    assert.equal(traces.length, 1);
    const [trace] = traces;
    assert.deepEqual(result.trace, trace);
    assert.equal(trace.traceId, result.id);
    assert.equal(trace.traceId, loading.active.traceId);
    assert.equal(trace.mode, 'inference');
    assert.equal(trace.status, 'abstained');
    const [loadSpan, decisionSpan] = trace.spans;
    assert.equal(loadSpan.name, 'laya.load');
    assert.equal(loadSpan.durationMs, result.loadMs);
    assert.equal(decisionSpan.name, 'laya.decision');
    assert.equal(decisionSpan.durationMs, result.inferenceMs);
    assert.equal(decisionSpan.threshold, 0.95);
    assert.equal(decisionSpan.choice, 'option-2');
    assert.deepEqual(decisionSpan.scores, { 'option-1': 0.1, 'option-2': 0.9 });
    assert.doesNotMatch(JSON.stringify(trace), /Pick the address|Texas|California/);
  } finally {
    load.resolve(model);
    decision.resolve(decisionResult);
    await pending;
  }
});

test('telemetry records a model load failure and clears the active stage', async (t) => {
  const origin = await startPlayground(t, async () => { throw new Error('private model path'); });
  const readTelemetry = async () => (await fetch(origin + '/telemetry')).json();
  assert.deepEqual(await readTelemetry(), { active: null, traces: [] });

  const response = await submitDecision(origin);
  assert.equal(response.status, 500);
  const result = await response.json();

  const { active, traces } = await readTelemetry();
  assert.equal(active, null);
  assert.equal(traces.length, 1);
  assert.deepEqual(result.trace, traces[0]);
  assert.equal(traces[0].status, 'failed');
  assert.equal(traces[0].failureCategory, 'unexpected_error');
  assert.equal(traces[0].spans[0].name, 'laya.load');
  assert.doesNotMatch(JSON.stringify(traces), /private model path/);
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
