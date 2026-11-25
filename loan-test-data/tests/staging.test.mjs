import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { promisify } from 'node:util';

import { stagingTransport } from '../staging.mjs';

const exec = promisify(execFile);
const secretRead = [
  'secretsmanager', 'get-secret-value', '--secret-id', 'staging-qa-ml-karateAPI-automated-test',
  '--query', 'SecretString', '--output', 'text', '--no-cli-pager',
];
const assumeRole = [
  'sts', 'assume-role', '--role-arn', 'arn:aws:iam::264207711414:role/staging-ml-karateAPI-automated-test',
  '--role-session-name', 'loan-test-data', '--query', 'Credentials', '--output', 'json', '--no-cli-pager',
];
const profileArgs = ['--profile', 'qa-fixture'];
const secret = {
  stagingauthclientid: 'fixture-client',
  stagingbv3apikey: 'fixture-bv-key',
  stagingbv3apisecret: 'fixture-bv-secret',
};
const assumedCredentials = {
  AccessKeyId: 'fixture-access-key',
  SecretAccessKey: 'fixture-secret-key',
  SessionToken: 'fixture-session-token',
};
const accessDenied = { stderr: 'AccessDeniedException: fixture denial' };
const credentialError = {
  code: 'staging_credentials',
  message: 'Could not load the staging credentials. Check the active staging AWS role and region.',
};

test('checks QA fixture settings before calling AWS', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [], { LOAN_QA_PHONE: '' });

  assert.equal(result.code, 'staging_setup');
  assert.deepEqual(commands, []);
});

test('loads standalone CB+ fixtures and reads the staging secret with the selected profile', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [{ body: secret }]);

  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
  assert.deepEqual(result.fixtures, {
    phone: '2025550100',
    verificationCode: '1234',
    emailDomain: 'example.test',
    authClientId: secret.stagingauthclientid,
    bvKey: secret.stagingbv3apikey,
    bvSecret: secret.stagingbv3apisecret,
  });
});

test('loads the file next to the server and applies environment overrides', async (t) => {
  const localFixtures = { phone: '2025550101', verificationCode: '0123', emailDomain: 'local.test' };
  const { result, commands } = await runCredentialLoader(t, [{ body: secret }], {
    LOAN_QA_PHONE: undefined, LOAN_QA_PHONE_CODE: undefined, LOAN_QA_EMAIL_DOMAIN: 'override.test',
  }, JSON.stringify(localFixtures));

  const { phone, verificationCode, emailDomain } = result.fixtures;
  assert.deepEqual({ phone, verificationCode, emailDomain }, { ...localFixtures, emailDomain: 'override.test' });
  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
});

test('loads a Lite fixture with only its email domain and Auth client ID', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [{ body: { stagingauthclientid: 'fixture-client' } }], {
    TEST_FIXTURE: 'lite', LOAN_QA_PHONE: undefined, LOAN_QA_PHONE_CODE: undefined, LOAN_QA_EMAIL_DOMAIN: undefined,
  }, JSON.stringify({ emailDomain: 'local.test' }));

  assert.deepEqual(result.fixtures, { authClientId: 'fixture-client', emailDomain: 'local.test' });
  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
});

test('loads a Core fixture with phone settings and only the Auth client ID', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [{ body: { stagingauthclientid: 'fixture-client' } }], {
    TEST_FIXTURE: 'core',
  });

  assert.deepEqual(result.fixtures, {
    authClientId: 'fixture-client', emailDomain: 'example.test', phone: '2025550100', verificationCode: '1234',
  });
  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
});

test('rejects malformed local fixtures before calling AWS', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [], { LOAN_QA_PHONE: undefined }, '{');

  assert.equal(result.code, 'staging_setup');
  assert.deepEqual(commands, []);
});

test('uses the default AWS credential chain when the profile is absent', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [{ body: secret }], { AWS_PROFILE: '' });

  assert.equal(result.fixtures.authClientId, secret.stagingauthclientid);
  assert.deepEqual(commands, [{ args: secretRead }]);
});

test('retries the secret read with the temporary role credentials after access is denied', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [
    accessDenied, { body: assumedCredentials }, { body: secret },
  ]);

  assert.equal(result.fixtures.authClientId, secret.stagingauthclientid);
  assert.deepEqual(commands, [
    { args: [...profileArgs, ...secretRead] },
    { args: [...profileArgs, ...assumeRole] },
    { args: secretRead, credentials: assumedCredentials },
  ]);
});

test('rejects a secret with missing required fields', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [{ body: { stagingauthclientid: 'fixture-client' } }]);

  assert.deepEqual(result, credentialError);
  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
});

test('returns a generic credential error when role assumption fails', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [
    accessDenied, { stderr: 'fixture-sensitive-diagnostic' },
  ]);

  assert.deepEqual(result, credentialError);
  assert.deepEqual(commands, [
    { args: [...profileArgs, ...secretRead] },
    { args: [...profileArgs, ...assumeRole] },
  ]);
});

test('rejects incomplete role credentials before the next secret read', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [
    accessDenied, { body: { AccessKeyId: 'fixture-access-key' } },
  ]);

  assert.deepEqual(result, credentialError);
  assert.deepEqual(commands, [
    { args: [...profileArgs, ...secretRead] },
    { args: [...profileArgs, ...assumeRole] },
  ]);
});

test('cancels an in-flight AWS command without trying a fallback', async (t) => {
  const { result, commands } = await runCredentialLoader(t, [
    { ...accessDenied, waitForCancellation: true },
  ], { AWS_STUB_CANCEL: '1' });

  assert.deepEqual(result, { message: 'Cancel the staging setup.' });
  assert.deepEqual(commands, [{ args: [...profileArgs, ...secretRead] }]);
});

test('rejects a missing endpoint path before sending a request', async () => {
  const request = stagingTransport({}, () => assert.fail('Staging request sent'));
  await assert.rejects(request('auth', 'POST', undefined), { code: 'invalid_endpoint' });
});

test('cancels the body of a rejected HTTP response', async () => {
  let cancelled = false;
  const body = new ReadableStream({ cancel() { cancelled = true; } });
  const request = stagingTransport({}, async () => new Response(body, { status: 503 }));

  await assert.rejects(request('user', 'GET', '/api/users/fixture-user/client-id'), {
    code: 'http_error',
    message: 'user returned HTTP 503.',
  });
  assert.equal(cancelled, true);
});

async function runCredentialLoader(t, responses, environment = {}, fixtureJson) {
  const directory = await mkdtemp(join(tmpdir(), 'loan-test-data-aws-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const moduleDirectory = join(directory, 'server');
  await mkdir(moduleDirectory);
  for (const moduleName of ['staging.mjs', 'workflow.mjs', 'laya-model.mjs', 'telemetry.mjs']) {
    await copyFile(new URL('../' + moduleName, import.meta.url), join(moduleDirectory, moduleName));
  }
  if (fixtureJson !== undefined) await writeFile(join(moduleDirectory, 'staging-fixtures.json'), fixtureJson);
  const commandLog = join(directory, 'commands.log');
  await symlink(process.execPath, join(directory, 'node'));
  await writeFile(commandLog, '');
  await writeFile(join(directory, 'aws'), '#!/usr/bin/env node\n(' + awsStub.toString() + ')();\n', { mode: 0o700 });
  const child = `
    import { watch } from 'node:fs';
    import { connectStaging } from './server/staging.mjs';

    const controller = new AbortController();
    const watcher = process.env.AWS_STUB_CANCEL === '1'
      ? watch(process.env.AWS_STUB_LOG, () => controller.abort(new Error('Cancel the staging setup.')))
      : undefined;
    try {
      const { fixtures } = await connectStaging(process.env.TEST_FIXTURE, { signal: controller.signal });
      console.log(JSON.stringify({ fixtures }));
    } catch (error) {
      console.log(JSON.stringify({ code: error.code, message: error.message }));
    } finally {
      watcher?.close();
    }
  `;
  const { stdout, stderr } = await exec(process.execPath, ['--input-type=module', '-e', child], {
    cwd: directory,
    timeout: 5000,
    env: {
      PATH: directory,
      AWS_PROFILE: 'qa-fixture',
      TEST_FIXTURE: 'cbplus-membership',
      LOAN_QA_PHONE: '2025550100',
      LOAN_QA_PHONE_CODE: '1234',
      LOAN_QA_EMAIL_DOMAIN: 'example.test',
      AWS_STUB_LOG: commandLog,
      AWS_STUB_RESPONSES: JSON.stringify(responses),
      ...environment,
    },
  });
  assert.equal(stderr, '');
  const commandLines = (await readFile(commandLog, 'utf8')).trim();
  const commands = commandLines ? commandLines.split('\n').map((line) => JSON.parse(line)) : [];
  return { result: JSON.parse(stdout), commands };
}

function awsStub() {
  const { appendFileSync, readFileSync } = require('node:fs');
  const log = process.env.AWS_STUB_LOG;
  const previous = readFileSync(log, 'utf8').trim();
  const responses = JSON.parse(process.env.AWS_STUB_RESPONSES);
  const response = responses[previous ? previous.split('\n').length : 0];
  const command = { args: process.argv.slice(2) };
  if (process.env.AWS_ACCESS_KEY_ID) {
    command.credentials = {
      AccessKeyId: process.env.AWS_ACCESS_KEY_ID,
      SecretAccessKey: process.env.AWS_SECRET_ACCESS_KEY,
      SessionToken: process.env.AWS_SESSION_TOKEN,
    };
  }
  appendFileSync(log, JSON.stringify(command) + '\n');
  if (response?.body) {
    console.log(JSON.stringify(response.body));
  } else {
    console.error(response?.stderr ?? 'Unexpected AWS CLI call');
    process.exitCode = 1;
    if (response?.waitForCancellation) {
      setTimeout(() => {
        appendFileSync(log, JSON.stringify({ finished: true }) + '\n');
      }, 3000);
    }
  }
}
