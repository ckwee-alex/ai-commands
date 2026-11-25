import { createInterface } from 'node:readline';

const requests = new Map();
const decisions = new Map();
const endpoints = new Map();
const operations = new Map();

function record(groups, key, duration, outcome) {
  if (typeof key !== 'string' || !Number.isFinite(duration) || typeof outcome !== 'string') return;
  if (!groups.has(key)) groups.set(key, { durations: [], outcomes: Object.create(null) });
  const group = groups.get(key);
  group.durations.push(duration);
  group.outcomes[outcome] = (group.outcomes[outcome] ?? 0) + 1;
}

function summarize(groups, showAbstentions = false) {
  return Object.fromEntries([...groups].sort(([a], [b]) => a.localeCompare(b)).map(([key, group]) => {
    const durations = new Float64Array(group.durations).sort();
    const outcomes = group.outcomes;
    const scored = (outcomes.accepted ?? 0) + (outcomes.abstained ?? 0);
    return [key, {
      count: durations.length,
      p95Ms: durations[Math.ceil(durations.length * 0.95) - 1],
      outcomes,
      ...(showAbstentions && { abstentionRate: scored ? (outcomes.abstained ?? 0) / scored : null }),
    }];
  }));
}

for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  let trace;
  try {
    trace = JSON.parse(line);
  } catch {
    continue;
  }
  if (trace?.event !== 'loan_test_data.trace' || trace.schemaVersion !== 1 ||
      !['preview', 'execute'].includes(trace.mode) || !Array.isArray(trace.spans)) continue;
  record(requests, trace.mode, trace.durationMs, trace.status);
  for (const span of trace.spans) {
    if (span?.name === 'laya.decision') {
      record(decisions, span.checkpoint, span.durationMs, span.outcome);
    } else if (span?.name === 'workflow.operation') {
      record(operations, span.operation, span.durationMs, span.failureCategory ?? span.outcome);
    } else if (span?.name === 'staging.http') {
      record(endpoints, span.service + '/' + span.operation + ' ' + span.method, span.durationMs, span.outcome);
    }
  }
}

process.stdout.write(JSON.stringify({
  requests: summarize(requests), decisions: summarize(decisions, true),
  operations: summarize(operations), staging: summarize(endpoints),
}, null, 2) + '\n');
