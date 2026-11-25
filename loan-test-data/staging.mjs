import { execFile } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { promisify } from 'node:util';

import { abortCategory, failureCategory } from './telemetry.mjs';
import { OperationError } from './workflow.mjs';

const exec = promisify(execFile);
const services = {
  auth: 'staging-auth-api', user: 'staging-user', lifecycle: 'staging-lifecycleapi', mfa: 'staging-mfaapi',
  bv: 'staging-bv3api', bve: 'staging-bvenrichmentapi-ai', bankInfo: 'staging-bvenrichmentinfoapi-ai',
  wallet: 'staging-walletapi',
  plus: 'staging-plusapi', subscription: 'staging-subscriptionapi', subscriptionPlatform: 'subscription-core-api',
  cbplus: 'staging-cbplus-api', loan: 'staging-loan-api',
};
const secretId = 'staging-qa-ml-karateAPI-automated-test';
const stagingFixtureFile = new URL('./staging-fixtures.json', import.meta.url);

export function stagingTransport(fixtures, fetchRequest = fetch) {
  return async (service, method, path, options = {}) => {
    const url = stagingUrl(service, path, options.query);
    const headers = { accept: 'application/json', ...options.headers };
    if (service === 'bv') {
      headers['BV3-API-KEY'] = fixtures.bvKey;
      headers['BV3-API-SECRET'] = fixtures.bvSecret;
    }
    if (service === 'bankInfo') headers.Authorization = fixtures.bveKey;
    if (options.body !== undefined) headers['content-type'] = 'application/json';

    const finish = options.trace?.span('staging.http', {
      operation: options.operationId, service, method,
    });
    const timeout = AbortSignal.timeout(25_000);
    const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
    let status;
    try {
      const response = await fetchRequest(url, {
        method, headers, redirect: 'error', signal, body: JSON.stringify(options.body),
      });
      status = response.status;
      if (!(options.statuses ?? [200]).includes(status)) {
        // Keep the HTTP error if body cleanup fails.
        response.body?.cancel().catch(() => {});
        throw new OperationError('http_error', service + ' returned HTTP ' + status + '.');
      }
      const body = await response.text();
      const payload = body ? JSON.parse(body) : null;
      finish?.({ outcome: 'passed', status });
      return payload;
    } catch (error) {
      const failure = stagingRequestError(error, signal, method);
      finish?.({ outcome: 'failed', status, failureCategory: failureCategory(failure) });
      throw failure;
    }
  };
}

function stagingUrl(service, path, query) {
  const message = 'The operation has no staging endpoint.';
  if (!Object.hasOwn(services, service) || typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) {
    throw new OperationError('invalid_endpoint', message);
  }
  const origin = new URL('https://' + services[service] + '.moneylion.io');
  const url = new URL(path, origin);
  if (url.origin !== origin.origin) throw new OperationError('invalid_endpoint', message);

  for (const [key, value] of Object.entries(query ?? {})) {
    url.searchParams.set(key, String(value));
  }
  return url;
}

function stagingRequestError(error, signal, method) {
  if (error instanceof OperationError && error !== signal.reason) return error;

  let code = 'request_failed';
  if (signal.aborted) code = abortCategory(signal);
  else if (error instanceof SyntaxError) code = 'invalid_response';
  const message = method === 'GET'
    ? 'The staging read failed.'
    : 'The staging write could not be confirmed. Inspect its effect before creating another account.';
  return new OperationError(code, message);
}

export async function connectStaging(fixture, { signal } = {}) {
  signal?.throwIfAborted();
  const qaFixtures = await readStagingFixtures(fixture !== 'lite', signal);
  signal?.throwIfAborted();
  const credentials = await readStagingCredentials(fixture, signal);
  const fixtures = { ...qaFixtures, ...credentials };
  return { request: stagingTransport(fixtures), fixtures };
}

async function readStagingFixtures(needsPhone, signal) {
  const {
    LOAN_QA_PHONE: phoneOverride,
    LOAN_QA_PHONE_CODE: codeOverride,
    LOAN_QA_EMAIL_DOMAIN: domainOverride,
  } = process.env;
  let fileFixtures;
  const needsPhoneFromFile = needsPhone && (phoneOverride === undefined || codeOverride === undefined);
  if (domainOverride === undefined || needsPhoneFromFile) {
    try {
      fileFixtures = JSON.parse(await readFile(stagingFixtureFile, { encoding: 'utf8', signal }));
    } catch (error) {
      signal?.throwIfAborted();
      if (error.code !== 'ENOENT') {
        throw new OperationError('staging_setup', 'Check the JSON format and read permissions for staging-fixtures.json.');
      }
    }
  }

  const phone = phoneOverride ?? fileFixtures?.phone;
  const verificationCode = codeOverride ?? fileFixtures?.verificationCode;
  const emailDomain = domainOverride ?? fileFixtures?.emailDomain;
  const validPhone = typeof phone === 'string' && /^\d{10}$/.test(phone) &&
    typeof verificationCode === 'string' && /^\d{4,8}$/.test(verificationCode);
  const validDomain = typeof emailDomain === 'string' && /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(emailDomain);
  if (!validDomain || (needsPhone && !validPhone)) {
    throw new OperationError('staging_setup', 'Set the approved staging fixtures in staging-fixtures.json or the server environment.');
  }
  return needsPhone ? { phone, verificationCode, emailDomain } : { emailDomain };
}

async function readStagingCredentials(fixture, signal) {
  try {
    const secret = await readStagingSecret(signal);
    const credentials = { authClientId: secret.stagingauthclientid };
    if (fixture === 'cbplus-membership') {
      credentials.bvKey = secret.stagingbv3apikey;
      credentials.bvSecret = secret.stagingbv3apisecret;
    }
    if (Object.values(credentials).every(isNonEmptyString)) return credentials;
  } catch {
    signal?.throwIfAborted();
  }
  throw new OperationError('staging_credentials', 'Could not load the staging credentials. Check the active staging AWS role and region.');
}

async function readStagingSecret(signal) {
  const profile = process.env.AWS_PROFILE;
  const profileArgs = profile ? ['--profile', profile] : [];
  const secretArgs = [
    'secretsmanager', 'get-secret-value', '--secret-id', secretId,
    '--query', 'SecretString', '--output', 'text', '--no-cli-pager',
  ];
  const commandOptions = { timeout: 20_000, signal };
  try {
    const { stdout } = await exec('aws', [...profileArgs, ...secretArgs], commandOptions);
    return JSON.parse(stdout);
  } catch (error) {
    signal?.throwIfAborted();
    if (!error.stderr?.includes('AccessDeniedException')) throw error;
  }

  const { stdout } = await exec('aws', [
    ...profileArgs, 'sts', 'assume-role', '--role-arn',
    'arn:aws:iam::264207711414:role/staging-ml-karateAPI-automated-test',
    '--role-session-name', 'loan-test-data', '--query', 'Credentials',
    '--output', 'json', '--no-cli-pager',
  ], commandOptions);
  const { AccessKeyId, SecretAccessKey, SessionToken } = JSON.parse(stdout);
  if (![AccessKeyId, SecretAccessKey, SessionToken].every(isNonEmptyString)) {
    throw new Error('The AWS role response is missing credentials.');
  }
  signal?.throwIfAborted();
  const { stdout: secretJson } = await exec('aws', secretArgs, {
    ...commandOptions,
    env: {
      ...process.env,
      AWS_ACCESS_KEY_ID: AccessKeyId,
      AWS_SECRET_ACCESS_KEY: SecretAccessKey,
      AWS_SESSION_TOKEN: SessionToken,
    },
  });
  return JSON.parse(secretJson);
}

function isNonEmptyString(value) {
  return typeof value === 'string' && value.length > 0;
}
