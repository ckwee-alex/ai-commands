import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { isIPv4 } from 'node:net';
import { randomBytes } from 'node:crypto';
import { pathToFileURL } from 'node:url';

import { loadModel, modelRevision } from './laya-model.mjs';
import { createTrace, failureCategory } from './telemetry.mjs';

const host = '127.0.0.1';
const template = await readFile(new URL('./laya-playground.html', import.meta.url), 'utf8');

export function createPlaygroundServer({ load = loadModel } = {}) {
  const token = randomBytes(32).toString('hex');
  const page = template.replace('__PLAYGROUND_TOKEN__', token);
  const traces = [];
  let idleTelemetry;
  let active = null;
  let running = false;
  let loaded = false;

  return createServer((request, response) => {
    const authority = host + ':' + request.socket.localPort;
    if (request.headers.host !== authority) return json(response, 403, { error: 'Use the loopback address.' });
    if (request.method === 'GET' && request.url === '/') {
      response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      return response.end(page);
    }
    if (request.method === 'GET' && request.url === '/telemetry') {
      if (active) return json(response, 200, { active, traces });
      writeJsonHeaders(response, 200);
      idleTelemetry ??= JSON.stringify({ active: null, traces });
      return response.end(idleTelemetry);
    }
    if (request.method !== 'POST' || request.url !== '/decision') return json(response, 404, { error: 'Route unavailable.' });
    return handleDecision(request, response, 'http://' + authority);
  });

  async function handleDecision(request, response, origin) {
    if (!allowsDecisionOrigin(request.headers, origin, token)) {
      return json(response, 403, { error: 'Reload the playground at ' + origin + ' and try again.' });
    }
    const contentType = request.headers['content-type']?.split(';', 1)[0].trim().toLowerCase();
    if (contentType !== 'application/json') {
      return json(response, 415, { error: 'Send the decision as JSON.' });
    }
    if (running) return json(response, 409, { error: 'A decision is already running.' });
    running = true;
    let trace;
    let finishStage;
    try {
      const parsed = await readDecisionInput(request);
      if (parsed.error) return json(response, parsed.status, { error: parsed.error });
      const { state, instructions, choices, threshold } = parsed.input;

      trace = createTrace({ mode: 'inference', write: null });
      active = { traceId: trace.traceId, stage: 'load' };
      const cold = !loaded;
      finishStage = trace.span('laya.load', { modelRevision, cold });
      const model = await load();
      loaded = true;
      const loadMs = finishStage({ outcome: 'passed' });

      active.stage = 'decision';
      const optionIds = choices.map((_, index) => 'option-' + (index + 1));
      finishStage = trace.span('laya.decision', { modelRevision, threshold, optionIds });
      const { answers, usage } = await model.systemOne(state, {
        decision: { type: 'choice', instructions, criteria: choices },
      });
      const { choice: pick, probabilities, answer_confidence: confidence } = answers.decision;
      const inputTokens = usage.input_tokens;
      const options = choices.map((label) => ({ label, value: probabilities[label] }));
      const result = confidence >= threshold ? 'accepted' : 'abstained';
      const inferenceMs = finishStage({
        outcome: result, choice: optionIds[choices.indexOf(pick)], confidence, inputTokens,
        scores: Object.fromEntries(options.map(({ value }, index) => [optionIds[index], value])),
        ...(result === 'abstained' && { reason: 'low_confidence' }),
      });
      const record = trace.finish(result);
      keepTrace(record);
      json(response, 200, {
        id: trace.traceId, source: 'live', revision: modelRevision, cold,
        options, pick, confidence, threshold, result, inputTokens, loadMs, inferenceMs,
        trace: record,
      });
    } catch (error) {
      let record;
      if (trace) {
        const category = failureCategory(error);
        finishStage({ outcome: 'failed', failureCategory: category });
        record = trace.finish('failed', category);
        keepTrace(record);
      }
      json(response, 500, {
        error: 'Laya could not complete the decision. Check the model cache and try shorter choices.',
        ...(record && { trace: record }),
      });
    } finally {
      active = null;
      running = false;
    }
  }

  function keepTrace(trace) {
    traces.unshift(trace);
    if (traces.length > 50) traces.pop();
    idleTelemetry = undefined;
  }
}

function allowsDecisionOrigin(headers, localOrigin, pageToken) {
  const { origin, 'x-playground-token': requestToken } = headers;
  if (origin === localOrigin) return true;
  if (requestToken !== pageToken) return false;
  return origin === undefined || origin === 'null' || isLoopbackOrigin(origin);
}

function isLoopbackOrigin(origin) {
  if (!URL.canParse(origin)) return false;
  const url = new URL(origin);
  if (url.origin !== origin || (url.protocol !== 'http:' && url.protocol !== 'https:')) return false;
  const { hostname } = url;
  return hostname === 'localhost' || hostname.endsWith('.localhost') || hostname === '[::1]' ||
    (hostname.startsWith('127.') && isIPv4(hostname));
}

async function readDecisionInput(request) {
  const chunks = [];
  let bodySize = 0;
  for await (const chunk of request) {
    bodySize += chunk.length;
    if (bodySize > 4096) return { status: 413, error: 'The request is too large.' };
    chunks.push(chunk);
  }
  let input;
  try {
    input = JSON.parse(Buffer.concat(chunks, bodySize).toString('utf8'));
  } catch {
    return { status: 400, error: 'Enter a valid request.' };
  }

  const { state, instructions, choices, threshold = 0.8 } = input ?? {};
  if (!hasText(state, 500) || !hasText(instructions, 180) ||
      !Array.isArray(choices) || choices.length < 2 || choices.length > 4 ||
      choices.some((choice) => !hasText(choice, 55)) || new Set(choices).size !== choices.length) {
    return { status: 400, error: 'Enter state, a question and two to four distinct choices.' };
  }
  if (!Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
    return { status: 400, error: 'Enter a threshold from 0 to 1.' };
  }
  return { input: { state, instructions, choices, threshold } };
}

function hasText(value, maxLength) {
  return typeof value === 'string' && value.length <= maxLength && value.trim().length > 0;
}

function json(response, status, body) {
  writeJsonHeaders(response, status);
  response.end(JSON.stringify(body));
}

function writeJsonHeaders(response, status) {
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = 8787;
  createPlaygroundServer().listen(port, host, () => {
    process.stderr.write('Laya playground: http://' + host + ':' + port + '\n');
  });
}
