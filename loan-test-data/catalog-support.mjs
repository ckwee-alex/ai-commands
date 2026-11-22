import { setTimeout as sleep } from 'node:timers/promises';

import { OperationError } from './workflow.mjs';

export function operation(id, previous, action, address) {
  return {
    id, address, requires: previous ? [previous] : [], provides: id,
    async run(state, { request, fixtures, pause = sleep }, signal) {
      const call = (service, method, path, options) =>
        request(service, method, path, { ...options, signal });
      await action(state, call, fixtures, signal, pause);
    },
  };
}

export function verify(condition, message) {
  if (!condition) throw new OperationError('unexpected_state', message);
}

export function required(value, name) {
  verify(typeof value === 'string' && value.length > 0, 'Missing ' + name + ' in the staging response.');
  return value;
}
