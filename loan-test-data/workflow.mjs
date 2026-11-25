import { modelRevision } from './laya-model.mjs';
import { failureCategory } from './telemetry.mjs';

const unsupportedRequest = /\b(?:existing|update|modify|convert|change|paid[ -]?off|past borrower|cbl0[256]|both|multiple)\b|\b(?:do not|don't)\s+create\b/i;
const productionTarget = /(?<!\b(?:not|never|don't)\s+)\b(?:in|on|against|use|target)\s+(?:(?:a|the)\s+)?(?:prod(?:uction)?|live\s+(?:moneylion\s+)?(?:app|environment))\b(?!-)/i;
const batchRequest = /\b(?:create|register|sign up)\s+(?!(?:a|an|one)\s)(?:[\w+-]+\s+){0,5}(?:users|accounts|members)\b/i;
const instacashLite = /\b(?:instacash|cash advance|ic)[ -]+lite\b/i;
const additionalAction = /\b(?:and|then|also)\s+(?:also\s+)?(?:activate|add|apply|complete|create|fund|link|onboard|open|set|sign|subscribe|verify)\b/i;
const additionalProduct = /\bwith\s+(?:(?:an?|the|active|open|current|cb\s*\+|cb[ -]?plus|credit builder plus)\s+)*(?:loans?|membership)\b/i;
const additionalVerification = /\bwith\s+(?:an?\s+)?(?:verified\s+email|linked\s+bank)\b/i;
const liteVerification = /\bwith\s+(?:an?\s+)?verified\s+(?:identity|phone)\b/i;

const fixtureChoices = {
  lite: 'Lite signup only',
  core: 'Core onboarding without membership',
  'cbplus-membership': 'Credit Builder Plus (CB+) membership and any Core onboarding needed to obtain it',
  other: 'Any other request',
};

const addressChoices = {
  default: 'No location specified, anywhere, default address, or California only',
  texas: 'Texas (TX) only, explicitly specified',
  other: 'Other location or multiple locations',
};

export class OperationError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

export async function createLoanTestData(input, { catalog, classify, decide, connect, signal, trace }) {
  const state = {};
  const completed = new Set();
  let currentOperationId;
  try {
    const { description, execute } = input;
    const selection = await classify(description);
    const rejection = goalRejectionMessage(description, selection, catalog);
    if (rejection) {
      trace?.span('intent.validation')({ outcome: 'rejected', reason: 'unsupported_goal' });
      return { status: 'no_match', message: rejection };
    }
    const { fixture } = selection;
    const { operations, terminalFact } = catalog[fixture];

    let connection;
    if (execute) {
      signal?.throwIfAborted();
      connection = await connect(fixture, { signal });
    }

    while (!completed.has(terminalFact)) {
      if (execute) signal?.throwIfAborted();
      const operation = await nextOperation(operations, description, completed, decide);
      if (execute) {
        signal?.throwIfAborted();
        currentOperationId = operation.id;
        await runOperation(operation, state, connection, signal, trace);
        currentOperationId = undefined;
      }
      completed.add(operation.id);
    }

    if (!execute) return { status: 'preview', fixture, operations: [...completed] };
    return formatCreatedAccount(fixture, state);
  } catch (error) {
    const message = error instanceof OperationError ? error.message : 'The request could not be completed.';
    return {
      status: 'failed', message, code: failureCategory(error, signal),
      ...(currentOperationId !== undefined && { operation: currentOperationId }),
      ...(state.email && { email: state.email }),
      ...(state.userId && { userId: state.userId }),
      completed: [...completed],
    };
  }
}

function goalRejectionMessage(description, selection, catalog) {
  if (productionTarget.test(description)) return 'This tool only creates staging accounts.';
  if (!selection || !Object.hasOwn(catalog, selection.fixture) || requestsUnsupportedWork(description, selection.fixture)) {
    return 'Describe a fresh Lite user or a fresh Core-onboarded user with optional standalone CB+ membership.';
  }
}

function requestsUnsupportedWork(description, fixture) {
  if (unsupportedRequest.test(description) || batchRequest.test(description) || instacashLite.test(description)) return true;
  if (fixture === 'cbplus-membership') return /\bloans?\b/i.test(description);
  return additionalAction.test(description) || additionalProduct.test(description) ||
    additionalVerification.test(description) || (fixture === 'lite' && liteVerification.test(description));
}

function formatCreatedAccount(fixture, { email, userId }) {
  const account = { status: 'created', fixture, email, userId };
  if (fixture === 'cbplus-membership') return { ...account, coreOnboarded: true, membership: 'active' };
  if (fixture === 'core') return { ...account, coreOnboarded: true };
  return account;
}

async function runOperation(operation, state, connection, signal, trace) {
  const finish = trace?.span('workflow.operation', { operation: operation.id });
  const context = trace ? {
    ...connection,
    request: (service, method, path, options) =>
      connection.request(service, method, path, { ...options, trace, operationId: operation.id }),
  } : connection;

  try {
    await operation.run(state, context, signal);
    finish?.({ outcome: 'passed' });
  } catch (error) {
    finish?.({ outcome: 'failed', failureCategory: failureCategory(error, signal) });
    throw error;
  }
}

async function nextOperation(operations, description, facts, decide) {
  const eligible = operations.filter((operation) =>
    operation.requires.every((fact) => facts.has(fact)) &&
    !facts.has(operation.id),
  );
  if (eligible.length === 1) return eligible[0];
  if (eligible.length === 0) {
    throw new OperationError('no_operation', 'No operation can advance the confirmed account state.');
  }

  const choice = await decide({ description, facts, eligible });
  const operation = eligible.find(({ id }) => id === choice);
  if (!operation) {
    throw new OperationError('ambiguous_checkpoint', 'Laya could not choose the next eligible operation.');
  }
  return operation;
}

export async function chooseFixture(description, model, trace) {
  const fixture = await scoreChoice({
    model, trace, checkpoint: 'fixture', state: description,
    instructions: 'Identify the requested test fixture.',
    criteria: fixtureChoices, threshold: 0.7, validChoice: (choice) => choice !== 'other',
  });
  if (!fixture) return null;
  if (fixture !== 'lite' && !(await usesDefaultAddress(description, model, trace))) return null;
  return { fixture };
}

async function usesDefaultAddress(description, model, trace) {
  const result = await scoreChoice({
    model, trace, checkpoint: 'address', state: description,
    instructions: 'Which address does the request specify? Choose default for any request that specifies no location.',
    criteria: addressChoices, threshold: 0.5, validChoice: (choice) => choice === 'default',
  });
  return result === 'default';
}

export async function chooseOperation({ description, facts, eligible }, model, trace) {
  const criteria = Object.fromEntries(eligible.map(({ id, label }) => [id, label ?? id]));
  return scoreChoice({
    model, trace, checkpoint: 'next', state: { goal: description, confirmed: [...facts] },
    instructions: 'Which eligible operation best advances the requested account state?',
    criteria: { ...criteria, unsupported: 'No clear choice among the current operations' },
    threshold: 0.8, validChoice: (choice) => Object.hasOwn(criteria, choice),
  });
}

async function scoreChoice({ model, trace, checkpoint, state, instructions, criteria, threshold, validChoice }) {
  const optionIds = Object.keys(criteria);
  const finish = trace?.span('laya.decision', { checkpoint, modelRevision, optionIds, threshold });
  try {
    const result = await model.systemOne(state, {
      [checkpoint]: { type: 'choice', instructions, criteria },
    });
    const { choice, answer_confidence: confidence, probabilities } = result.answers[checkpoint];
    const known = Object.hasOwn(criteria, choice);
    const enough = Number.isFinite(confidence) && confidence >= threshold;
    const accepted = known && enough && validChoice(choice);
    finish?.({
      outcome: accepted ? 'accepted' : 'abstained',
      ...(!accepted && { reason: enough ? 'ineligible_choice' : 'low_confidence' }),
      ...(known && { choice }),
      ...(Number.isFinite(confidence) && { confidence }),
      scores: Object.fromEntries(optionIds.filter((id) => Number.isFinite(probabilities?.[id]))
        .map((id) => [id, probabilities[id]])),
      ...(Number.isFinite(result.usage?.input_tokens) && { inputTokens: result.usage.input_tokens }),
    });
    return accepted ? choice : null;
  } catch (error) {
    finish?.({ outcome: 'failed', failureCategory: failureCategory(error) });
    throw error;
  }
}
