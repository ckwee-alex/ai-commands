import { randomUUID } from 'node:crypto';
import { performance } from 'node:perf_hooks';

const failureCodes = new Set([
  'ambiguous_checkpoint', 'busy', 'cancelled', 'http_error', 'invalid_endpoint',
  'invalid_response', 'no_operation', 'timeout',
  'request_failed', 'staging_credentials', 'staging_setup', 'unexpected_state',
]);

export function abortCategory(signal) {
  return signal.reason?.name === 'TimeoutError' ? 'timeout' : 'cancelled';
}

export function failureCategory(error, signal) {
  if (signal?.aborted && (Object.is(error, signal.reason) ||
      (error?.name === 'AbortError' && Object.is(error.cause, signal.reason)))) {
    return abortCategory(signal);
  }
  if (failureCodes.has(error?.code)) return error.code;
  if (error?.name === 'TimeoutError') return 'timeout';
  if (error?.name === 'AbortError') return 'cancelled';
  return 'unexpected_error';
}

export function createTrace({ execute, write = (line) => process.stderr.write(line) }) {
  const traceId = randomUUID();
  const timestamp = new Date().toISOString();
  const start = performance.now();
  const spans = [];
  let finished = false;
  return {
    traceId,
    span(name, fields = {}) {
      const began = performance.now();
      const span = { name, ...fields, offsetMs: Math.round(began - start) };
      spans.push(span);
      return (result) => {
        Object.assign(span, result, { durationMs: Math.round(performance.now() - began) });
      };
    },
    finish(status, category) {
      if (finished) return;
      finished = true;
      write(JSON.stringify({
        schemaVersion: 1, event: 'loan_test_data.trace', traceId, timestamp,
        mode: execute ? 'execute' : 'preview', status,
        ...(category && { failureCategory: category }),
        durationMs: Math.round(performance.now() - start), spans,
      }) + '\n');
    },
  };
}
