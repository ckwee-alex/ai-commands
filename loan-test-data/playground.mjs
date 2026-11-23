import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';
import { randomBytes, randomUUID } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { loadModel, modelRevision } from './laya-model.mjs';

const host = '127.0.0.1';
const template = await readFile(new URL('./laya-playground.html', import.meta.url), 'utf8');

function json(response, status, body) {
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify(body));
}

export function createPlaygroundServer({ load = loadModel } = {}) {
  const token = randomBytes(32).toString('hex');
  const page = template.replace('__PLAYGROUND_TOKEN__', token);
  let running = false;
  let loaded = false;

  return createServer(async (request, response) => {
    const authority = host + ':' + request.socket.localPort;
    const origin = 'http://' + authority;
    if (request.headers.host !== authority) return json(response, 403, { error: 'Use the loopback address.' });
    if (request.method === 'GET' && request.url === '/') {
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      return response.end(page);
    }
    if (request.method !== 'POST' || request.url !== '/decision') return json(response, 404, { error: 'Route unavailable.' });
    const requestOrigin = request.headers.origin;
    const privateOrigin = requestOrigin === undefined || requestOrigin === 'null';
    const pageTokenMatches = request.headers['x-playground-token'] === token;
    if (requestOrigin !== origin && !(privateOrigin && pageTokenMatches)) {
      return json(response, 403, { error: 'Reload the playground at ' + origin + ' and try again.' });
    }
    const contentType = request.headers['content-type']?.split(';', 1)[0].trim().toLowerCase();
    if (contentType !== 'application/json') {
      return json(response, 415, { error: 'Send the decision as JSON.' });
    }
    if (running) return json(response, 409, { error: 'A decision is already running.' });
    running = true;
    try {
      const chunks = [];
      let bodySize = 0;
      for await (const chunk of request) {
        bodySize += chunk.length;
        if (bodySize > 4096) return json(response, 413, { error: 'The request is too large.' });
        chunks.push(chunk);
      }
      let input;
      try {
        input = JSON.parse(Buffer.concat(chunks, bodySize).toString('utf8'));
      } catch {
        return json(response, 400, { error: 'Enter a valid request.' });
      }
      const { state, instructions, choices } = input ?? {};
      if (typeof state !== 'string' || state.trim().length === 0 || state.length > 500 ||
          typeof instructions !== 'string' || instructions.trim().length === 0 || instructions.length > 180 ||
          !Array.isArray(choices) || choices.length < 2 || choices.length > 4 ||
          choices.some((choice) => typeof choice !== 'string' || choice.trim().length === 0 || choice.length > 55) ||
          new Set(choices).size !== choices.length) {
        return json(response, 400, { error: 'Enter state, a question and two to four distinct choices.' });
      }
      const start = performance.now();
      const cold = !loaded;
      const model = await load();
      loaded = true;
      const startInference = performance.now();
      const result = await model.systemOne(state, {
        decision: { type: 'choice', instructions, criteria: choices },
      });
      json(response, 200, {
        id: randomUUID(), source: 'live', revision: modelRevision, cold,
        options: choices.map((label) => ({ label, value: result.answers.decision.probabilities[label] })),
        pick: result.answers.decision.choice, confidence: result.answers.decision.answer_confidence,
        inputTokens: result.usage.input_tokens, loadMs: Math.round(startInference - start),
        inferenceMs: Math.round(performance.now() - startInference),
      });
    } catch {
      json(response, 500, { error: 'Laya could not complete the decision. Check the model cache and try shorter choices.' });
    } finally {
      running = false;
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = 8787;
  createPlaygroundServer().listen(port, host, () => {
    process.stderr.write('Laya playground: http://' + host + ':' + port + '\n');
  });
}
