const unsupportedRequest = /\b(?:existing|update|modify|convert|change|paid[ -]?off|past borrower|prod(?:uction)?|cbl0[256]|both|multiple)\b|\b(?:do not|don't)\s+create\b/i;
const liteAccount = /\blite(?:[ -]+(?:qa|test|staging))*[ -]+(?:user|account)\b/i;
const coreAccount = /\bcore(?:[ -]+onboard(?:ed|ing)?|(?:[ -]+(?:qa|test|staging))*[ -]+(?:user|account))\b/i;
const cbplusMember = /\b(?:cb\s*\+|cb[ -]?plus|credit builder plus)(?!\w)/i;
const instacashLite = /\b(?:instacash|cash advance|ic)[ -]+lite\b/i;
const additionalAction = /\b(?:and|then|also)\s+(?:also\s+)?(?:activate|add|apply|complete|create|fund|link|onboard|open|set|sign|subscribe|verify)\b/i;
const additionalProduct = /\bwith\s+(?:(?:an?|the|active|open|current|cb\s*\+|cb[ -]?plus|credit builder plus)\s+)*(?:loans?|membership)\b/i;
const additionalVerification = /\bwith\s+(?:an?\s+)?(?:verified\s+email|linked\s+bank)\b/i;
const liteVerification = /\bwith\s+(?:an?\s+)?verified\s+(?:identity|phone)\b/i;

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
    if (!selection || !Object.hasOwn(catalog, selection.fixture)) {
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
  if (unsupportedRequest.test(description)) return null;

  const lite = liteAccount.test(description);
  const core = coreAccount.test(description);
  if (!lite && cbplusMember.test(description)) {
    return core ? chooseCoreMembership(description, model) : null;
  }
  if (!lite && !core) return null;

  if (instacashLite.test(description) ||
      additionalAction.test(description) || additionalProduct.test(description) ||
      additionalVerification.test(description) || (lite && liteVerification.test(description))) return null;

  const expected = lite ? 'lite' : 'core';
  const criteria = lite ? {
    lite: 'A fresh MoneyLion Lite user or account, created through signup only',
    other: 'A different fixture or a request for additional account changes, onboarding, membership, or loans',
  } : {
    core: 'Create a new MoneyLion user and complete Core onboarding (pass identity verification).',
    other: 'The request needs a different fixture or additional work.',
  };
  const fixture = await scoreChoice({
    model, checkpoint: 'fixture', state: description,
    instructions: lite ? 'Which staging fixture does the request need?' : 'Does the request match this staging fixture?',
    criteria, threshold: lite ? 0.8 : 0.75, validChoice: (choice) => choice === expected,
  });
  if (fixture === 'core' && !(await usesDefaultAddress(description, model))) return null;
  return fixture ? { fixture } : null;
}

async function chooseCoreMembership(description, model) {
  if (/\bloans?\b/i.test(description)) return null;
  const fixture = await scoreChoice({
    model, checkpoint: 'fixture', state: description,
    instructions: 'Does the request match this staging fixture?',
    criteria: {
      'cbplus-membership': 'Create one fresh MoneyLion user, complete Core onboarding, and enroll the user in standalone CB+ (Credit Builder Plus) membership.',
      other: 'A different fixture, a loan application, an existing user, or additional requested account changes.',
    },
    threshold: 0.75, validChoice: (choice) => choice === 'cbplus-membership',
  });
  return fixture && await usesDefaultAddress(description, model) ? { fixture } : null;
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
