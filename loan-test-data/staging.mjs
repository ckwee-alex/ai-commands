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
    if (!Object.hasOwn(services, service) || !path.startsWith('/') || path.startsWith('//')) {
      throw new OperationError('invalid_endpoint', 'The operation has no staging endpoint.');
    }
    const origin = new URL('https://' + services[service] + '.moneylion.io');
    const url = new URL(path, origin);
    if (url.origin !== origin.origin) {
      throw new OperationError('invalid_endpoint', 'The operation has no staging endpoint.');
    }
    for (const [key, value] of Object.entries(options.query ?? {})) {
      url.searchParams.set(key, String(value));
    }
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
    let status;
    const timeout = AbortSignal.timeout(25_000);
    const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
    try {
      const response = await fetchRequest(url, {
        method, headers, redirect: 'error', signal, body: JSON.stringify(options.body),
      });
      status = response.status;
      if (!(options.statuses ?? [200]).includes(status)) {
        throw new OperationError('http_error', service + ' returned HTTP ' + response.status + '.');
      }
      const body = await response.text();
      const payload = body ? JSON.parse(body) : null;
      finish?.({ outcome: 'passed', status });
      return payload;
    } catch (error) {
      const isHttpError = error instanceof OperationError && error !== signal.reason;
      const category = isHttpError ? failureCategory(error)
        : signal.aborted ? abortCategory(signal)
        : error instanceof SyntaxError ? 'invalid_response' : 'request_failed';
      finish?.({ outcome: 'failed', status, failureCategory: category });
      if (isHttpError) throw error;
      throw new OperationError(category,
        method === 'GET' ? 'The staging read failed.' : 'The staging write could not be confirmed. Inspect its effect before creating another account.');
    }
  };
}

export async function connectStaging(fixture) {
  const qaFixtures = await readStagingFixtures(fixture !== 'lite');

  let credentials;
  try {
    const secret = await readStagingSecret();
    credentials = { authClientId: secret.stagingauthclientid };
    if (fixture === 'cbplus-membership') {
      credentials.bvKey = secret.stagingbv3apikey;
      credentials.bvSecret = secret.stagingbv3apisecret;
    }
    if (Object.values(credentials).some((value) => typeof value !== 'string' || !value)) {
      throw new Error('Missing key');
    }
  } catch {
    throw new OperationError('staging_credentials', 'Could not load the staging credentials. Check the active staging AWS role and region.');
  }

  const fixtures = { ...qaFixtures, ...credentials };
  return { request: stagingTransport(fixtures), fixtures };
}

async function readStagingFixtures(needsPhone) {
  const {
    LOAN_QA_PHONE: phoneOverride,
    LOAN_QA_PHONE_CODE: codeOverride,
    LOAN_QA_EMAIL_DOMAIN: domainOverride,
  } = process.env;
  let local;
  if (domainOverride === undefined || (needsPhone && [phoneOverride, codeOverride].includes(undefined))) {
    try {
      local = JSON.parse(await readFile(stagingFixtureFile, 'utf8'));
    } catch (error) {
      if (error.code !== 'ENOENT') {
        throw new OperationError('staging_setup', 'Check the JSON format and read permissions for staging-fixtures.json.');
      }
    }
  }

  const phone = phoneOverride ?? local?.phone;
  const verificationCode = codeOverride ?? local?.verificationCode;
  const emailDomain = domainOverride ?? local?.emailDomain;
  const validPhone = typeof phone === 'string' && /^\d{10}$/.test(phone) &&
    typeof verificationCode === 'string' && /^\d{4,8}$/.test(verificationCode);
  const validDomain = typeof emailDomain === 'string' && /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(emailDomain);
  if (!validDomain || (needsPhone && !validPhone)) {
    throw new OperationError('staging_setup', 'Set the approved staging fixtures in staging-fixtures.json or the server environment.');
  }
  return needsPhone ? { phone, verificationCode, emailDomain } : { emailDomain };
}

async function readStagingSecret() {
  const profile = process.env.AWS_PROFILE;
  const profileArgs = profile ? ['--profile', profile] : [];
  const args = [
    'secretsmanager', 'get-secret-value', '--secret-id', secretId,
    '--query', 'SecretString', '--output', 'text', '--no-cli-pager',
  ];
  const direct = { timeout: 20_000 };
  try {
    const { stdout } = await exec('aws', [...profileArgs, ...args], direct);
    return JSON.parse(stdout);
  } catch (error) {
    if (!error.stderr?.includes('AccessDeniedException')) throw error;
  }

  const { stdout } = await exec('aws', [
    ...profileArgs, 'sts', 'assume-role', '--role-arn',
    'arn:aws:iam::264207711414:role/staging-ml-karateAPI-automated-test',
    '--role-session-name', 'loan-test-data', '--query', 'Credentials',
    '--output', 'json', '--no-cli-pager',
  ], direct);
  const credentials = JSON.parse(stdout);
  const { stdout: secret } = await exec('aws', args, {
    ...direct,
    env: {
      ...process.env,
      AWS_ACCESS_KEY_ID: credentials.AccessKeyId,
      AWS_SECRET_ACCESS_KEY: credentials.SecretAccessKey,
      AWS_SESSION_TOKEN: credentials.SessionToken,
    },
  });
  return JSON.parse(secret);
}
