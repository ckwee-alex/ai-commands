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

export async function createLoanTestData(input, { catalog, classify, decide, connect, signal }) {
  let operation;
  const state = {};
  const completed = new Set();
  try {
    const selection = await classify(input.description);
    if (productionTarget.test(input.description)) {
      return { status: 'no_match', message: 'This tool only creates staging accounts.' };
    }
    if (!selection || !Object.hasOwn(catalog, selection.fixture) ||
        requestsUnsupportedWork(input.description, selection.fixture)) {
      return { status: 'no_match', message: 'Describe a fresh Lite user or a fresh Core-onboarded user with optional standalone CB+ membership.' };
    }
    const { fixture } = selection;
    const { operations, terminalFact } = catalog[fixture];

    let connection;
    if (input.execute) {
      signal?.throwIfAborted();
      connection = await connect(fixture);
    }

    while (!completed.has(terminalFact)) {
      if (input.execute) signal?.throwIfAborted();
      operation = undefined;
      operation = await nextOperation(operations, input.description, completed, decide);
      if (input.execute) await operation.run(state, connection, signal);
      completed.add(operation.id);
    }

    if (!input.execute) return { status: 'preview', fixture, operations: [...completed] };

    const account = { status: 'created', fixture, email: state.email, userId: state.userId };
    if (fixture === 'cbplus-membership') return { ...account, coreOnboarded: true, membership: 'active' };
    if (fixture === 'core') return { ...account, coreOnboarded: true };
    return account;
  } catch (error) {
    const message = error instanceof OperationError ? error.message : 'The request could not be completed.';
    return {
      status: 'failed', message, code: error instanceof OperationError ? error.code : 'unexpected_error',
      ...(operation && { operation: operation.id }),
      ...(state.email && { email: state.email }),
      ...(state.userId && { userId: state.userId }),
      completed: [...completed],
    };
  }
}

function requestsUnsupportedWork(description, fixture) {
  if (unsupportedRequest.test(description) || batchRequest.test(description) || instacashLite.test(description)) return true;
  if (fixture === 'cbplus-membership') return /\bloans?\b/i.test(description);
  return additionalAction.test(description) || additionalProduct.test(description) ||
    additionalVerification.test(description) || (fixture === 'lite' && liteVerification.test(description));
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

export async function chooseFixture(description, model) {
  const fixture = await scoreChoice({
    model, checkpoint: 'fixture', state: description,
    instructions: 'Identify the requested test fixture.',
    criteria: fixtureChoices, threshold: 0.7, validChoice: (choice) => choice !== 'other',
  });
  if (!fixture) return null;
  if (fixture !== 'lite' && !(await usesDefaultAddress(description, model))) return null;
  return { fixture };
}

async function usesDefaultAddress(description, model) {
  const result = await scoreChoice({
    model, checkpoint: 'address', state: description,
    instructions: 'Which address does the request specify? Choose default for any request that specifies no location.',
    criteria: addressChoices, threshold: 0.5, validChoice: (choice) => choice === 'default',
  });
  return result === 'default';
}

export async function chooseOperation({ description, facts, eligible }, model) {
  const criteria = Object.fromEntries(eligible.map(({ id, label }) => [id, label ?? id]));
  return scoreChoice({
    model, checkpoint: 'next', state: { goal: description, confirmed: [...facts] },
    instructions: 'Which eligible operation best advances the requested account state?',
    criteria: { ...criteria, unsupported: 'No clear choice among the current operations' },
    threshold: 0.8, validChoice: (choice) => Object.hasOwn(criteria, choice),
  });
}

async function scoreChoice({ model, checkpoint, state, instructions, criteria, threshold, validChoice }) {
  const result = await model.systemOne(state, {
    [checkpoint]: { type: 'choice', instructions, criteria },
  });
  const { choice, answer_confidence: confidence } = result.answers[checkpoint];
  const accepted = Object.hasOwn(criteria, choice) &&
    Number.isFinite(confidence) && confidence >= threshold && validChoice(choice);
  return accepted ? choice : null;
}
