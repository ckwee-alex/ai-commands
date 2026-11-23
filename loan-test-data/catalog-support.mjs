import { setTimeout as sleep } from 'node:timers/promises';

import { OperationError } from './workflow.mjs';

export function operation(id, prerequisite, action) {
  return {
    id, requires: prerequisite ? [prerequisite] : [],
    async run(state, { request, fixtures, pause = sleep }, signal) {
      const call = (service, method, path, options) =>
        request(service, method, path, { signal, ...options });
      await action(state, { call, fixtures, signal, pause });
    },
  };
}

export async function poll(read, { signal, pause, attempts, interval, message }) {
  const deadline = AbortSignal.timeout(attempts * interval);
  const pollSignal = signal ? AbortSignal.any([signal, deadline]) : deadline;

  try {
    for (let attempt = 1; attempt <= attempts; attempt++) {
      pollSignal.throwIfAborted();
      if (await read(pollSignal)) return;
      if (attempt < attempts) await pause(interval, undefined, { signal: pollSignal });
    }
  } catch (error) {
    if (!deadline.aborted || signal?.aborted) throw error;
  }
  throw new OperationError('unexpected_state', message);
}

export function verify(condition, message) {
  if (!condition) throw new OperationError('unexpected_state', message);
}

export function required(value, name) {
  verify(typeof value === 'string' && value.length > 0, 'Missing ' + name + ' in the staging response.');
  return value;
}
