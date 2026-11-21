import { modelRevision } from './laya-model.mjs';
import { failureCategory } from './telemetry.mjs';

const terminalFact = 'verified';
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

export async function chooseAddress(description, model, trace) {
  const member = /\b(?:cb\s*\+|cb[ -]?plus|credit builder plus)(?!\w)/i;
  const loanPhrase = String.raw`\b(?:active|open|current)\s+(?:${member.source}\s+)?loans?\b`;
  const noLoan = new RegExp(String.raw`\b(?:no|without(?: an?)?|zero)\s+${loanPhrase}`, 'gi');
  const requestedLoan = new RegExp(loanPhrase, 'i');
  const unsupported = /\b(?:existing|update|modify|convert|change|paid[ -]?off|past borrower|production|cbl0[25]|both|multiple)\b|\b(?:do not|don't)\s+create\b/i;
  const texas = /\b(?:texas|tx)\b/i.test(description);
  const california = /\b(?:california|ca)\b/i.test(description);
  const remaining = description.replace(noLoan, '');
  if (!member.test(description) || remaining === description || unsupported.test(description) ||
      (texas && california) || requestedLoan.test(remaining)) {
    trace?.span('intent.validation')({ outcome: 'rejected', reason: 'unsupported_goal' });
    return null;
  }

  const expected = texas ? 'texas' : 'default';
  const result = await scoreChoice({
    model, trace, checkpoint: 'address', state: description,
    instructions: 'Which address does the request specify? Choose default for any request that specifies no location.',
    criteria: addressChoices, threshold: texas ? 0.8 : 0.5,
    validChoice: (choice) => choice === expected,
  });
  return result === 'default' ? 'standard' : result;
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

async function nextOperation(catalog, input, address, facts, decide) {
  const eligible = catalog.filter((operation) =>
    (!operation.address || operation.address === address) &&
    operation.requires.every((fact) => facts.has(fact)) &&
    !facts.has(operation.provides),
  );
  if (eligible.length === 1) return eligible[0];
  if (eligible.length === 0) {
    throw new OperationError('no_operation', 'No operation can advance the confirmed account state.');
  }

  const choice = await decide({ description: input.description, facts, eligible });
  const operation = eligible.find(({ id }) => id === choice);
  if (!operation) {
    throw new OperationError('ambiguous_checkpoint', 'Laya could not choose the next eligible operation.');
  }
  return operation;
}

export async function createLoanTestData(input, { catalog, classify, decide, connect, signal, trace }) {
  let address;
  let operation;
  const state = {};
  const completed = [];
  try {
    address = await classify(input.description);
    if (!address) {
      return { status: 'no_match', message: 'Describe a fresh CB+ member with no active loan, using California or Texas.' };
    }

    const facts = new Set();
    if (!input.execute) {
      while (!facts.has(terminalFact)) {
        operation = undefined;
        operation = await nextOperation(catalog, input, address, facts, decide);
        completed.push(operation.id);
        facts.add(operation.provides);
      }
      return { status: 'preview', address, operations: completed };
    }

    signal?.throwIfAborted();
    const call = await connect();
    while (!facts.has(terminalFact)) {
      signal?.throwIfAborted();
      operation = undefined;
      operation = await nextOperation(catalog, input, address, facts, decide);
      const finish = trace?.span('workflow.operation', { operation: operation.id });
      try {
        const context = trace ? {
          ...call,
          request: (service, method, path, options) =>
            call.request(service, method, path, { ...options, trace, operationId: operation.id }),
        } : call;
        await operation.run(state, context, signal);
        finish?.({ outcome: 'passed' });
      } catch (error) {
        finish?.({ outcome: 'failed', failureCategory: failureCategory(error) });
        throw error;
      }
      facts.add(operation.provides);
      completed.push(operation.id);
    }
    return {
      status: 'created', address, email: state.email, userId: state.userId,
      membership: 'active', activeLoan: false, application: 'withdrawn',
    };
  } catch (error) {
    const message = error instanceof OperationError ? error.message : 'The request could not be completed.';
    return {
      status: 'failed', message, code: failureCategory(error),
      ...(operation && { operation: operation.id }),
      ...(state.email && { email: state.email }),
      ...(state.userId && { userId: state.userId }),
      completed,
    };
  }
}
