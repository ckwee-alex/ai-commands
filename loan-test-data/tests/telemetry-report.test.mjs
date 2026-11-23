import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

test('trace report calculates nearest-rank p95 and abstention rate', () => {
  const input = ['Other MCP stderr', ...Array.from({ length: 20 }, (_, index) => JSON.stringify({
    schemaVersion: 1, event: 'loan_test_data.trace', mode: 'preview', status: 'preview',
    durationMs: index + 1, spans: [{
      name: 'laya.decision', checkpoint: 'address', durationMs: 4, outcome: index < 5 ? 'abstained' : 'accepted',
    }],
  }))].join('\n');
  const reportPath = fileURLToPath(new URL('../telemetry-report.mjs', import.meta.url));
  const output = spawnSync(process.execPath, [reportPath], { input, encoding: 'utf8' });
  assert.equal(output.status, 0, output.stderr);
  const report = JSON.parse(output.stdout);
  assert.equal(report.requests.preview.p95Ms, 19);
  assert.equal(report.decisions.address.abstentionRate, 0.25);
});
