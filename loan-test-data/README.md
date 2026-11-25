# Loan test data

Use this local MCP server to create a fresh Lite user, Core-onboarded user, or standalone CB+ member on staging. Core and standalone CB+ use the California QA address.

## Set up the server

The server uses MCP TypeScript SDK v2. Use an MCP client that supports stdio with protocol revision `2026-07-28`. The client starts the server when it connects.

1. Install Node.js 22 or later.
2. Install the dependencies from the repository root.

   ```sh
   npm --prefix loan-test-data ci
   ```

3. Get the absolute paths for the client configuration. Run these commands from the repository root.

   ```sh
   command -v node
   printf '%s\n' "$PWD/loan-test-data/server.mjs"
   ```

4. Add a stdio server named `loan-test-data` to your MCP client. Use the first path as the command and the second path as its only argument. If your client uses `mcpServers` JSON, replace the example paths with the paths from step 3.

   ```json
   {
     "mcpServers": {
       "loan-test-data": {
         "command": "/absolute/path/to/node",
         "args": ["/absolute/path/to/ai-commands/loan-test-data/server.mjs"]
       }
     }
   }
   ```

5. Reload the client configuration and check that the client lists `create_loan_test_data`.

### Check the connection from a terminal

Run this test from the repository root. It starts the server over stdio and checks the tool list.

```sh
node --test --test-name-pattern '^local MCP lists the tool over modern stdio$' loan-test-data/tests/server.test.mjs
```

To start the process directly, run `npm --prefix loan-test-data start` from the repository root. The process waits for MCP messages on standard input. Press `Ctrl+C` to stop it.

### Preview an account

Call `create_loan_test_data` with a description of the account. Laya evaluates all three fixtures for each request. The default returns a preview. The server returns `no_match` for unclear or unsupported requests. The first request can download about 1.7 GB of Laya weights.

```json
{
  "description": "Create a Lite user"
}
```

For this example, check that `status` is `preview` and `fixture` is `lite`.

Use `Create a Core-onboarded user` to preview the Core fixture. Use `Create a user with CB+ membership` to preview Core onboarding and standalone CB+ enrollment.

## Open the Laya playground

Install Node.js and the dependencies as described in steps 1 and 2 of [Set up the server](#set-up-the-server). From the repository root, start the playground.

```sh
node loan-test-data/playground.mjs
```

Open the playground in a browser. [Local playground](http://127.0.0.1:8787)

To use a local port preview, forward requests to `127.0.0.1:8787`. Use that address as the upstream `Host` header. Open the HTTP or HTTPS preview URL with a loopback IP address, `localhost`, or a hostname that ends in `.localhost`. Reload the page after you restart the playground.

Select **Run decision**. The **Decision** panel shows the option scores, model load time, inference time, and input token count. Change **Minimum confidence** to see when the decision abstains.

### View live telemetry

Watch the current inference stage in **Observability** on the same page. When the run ends, **Observability** shows its timeline, scores, and threshold. The trace identifies options by position, such as `option-1`.

Open **History** to inspect an earlier request. Select its trace ID to open it in **Observability**. For decisions from this tab, **History** shows the top choice and confidence.

Select **Export this tab’s runs** to save decisions from this tab as JSON. The export omits the state and question.

The server keeps its last 50 finished traces in memory. A server restart clears them. The page keeps traces from this tab until you reload or close it.

The playground runs one decision at a time. If you see **A decision is already running** (HTTP 409), wait for the active run to finish and try again.

## Create a staging account

1. Start the approved staging AWS session. Set `AWS_PROFILE` for the server if you use a named profile. Configure the AWS region for the secret. Install the AWS CLI and add it to the server's PATH.
2. Save the approved fixture values in `loan-test-data/staging-fixtures.json`. Git ignores this file. Set `emailDomain` for all fixtures. Set `phone` and `verificationCode` for each fixture that completes Core onboarding. Use strings for the fields.

   ```json
   {
     "emailDomain": "<QA email domain>",
     "phone": "<ten-digit test phone number>",
     "verificationCode": "<four- to eight-digit test code>"
   }
   ```

   Set an environment variable to override its field.

   | Variable | Fixture field |
   | --- | --- |
   | `LOAN_QA_EMAIL_DOMAIN` | `emailDomain` |
   | `LOAN_QA_PHONE` | `phone` |
   | `LOAN_QA_PHONE_CODE` | `verificationCode` |

3. Set `execute` to `true` in the tool arguments. Allow up to five minutes for the request in your MCP client.
4. Use the returned QA email and user ID for the journey. If a request fails, use the operation and completed steps to inspect the account. Check the effect of an unconfirmed write before you try again. For signup, search by the generated email.

### Lite signup

The Lite fixture sends two requests to `staging-auth-api.moneylion.io`.

1. `POST /api/authorize` creates the signup session.
2. `POST /api/sign-up` creates the user. The tool returns the email and user ID.

Auth calls User API through `POST /api/users/v2`. User API publishes a user creation event. The Subscription staging configuration enables a listener that creates the Lite subscription and signs its initial agreements asynchronously.

Karate continues with the `userId` from signup and calls other services directly. The mobile app opens Auth Web for signup. It exchanges the authorization code after signup to start a signed-in session. A separate sign-in can require email verification. Use a QA email domain that can receive the code if you need to verify sign-in.

### Core onboarding

The Core fixture returns the QA email, user ID, and `coreOnboarded: true` after these steps.

1. Auth authorizes signup and creates the user with a date of birth.
2. Lifecycle saves the Core address. MFA creates the QA phone session and challenge. User API saves the verified phone number.
3. Lifecycle checks the test SSN and runs identity verification through `POST /verify/v6/idv`. If Lifecycle requires signed agreements, the fixture requests the `IDV` agreement set from Subscription API. It signs unsigned agreements and tries IDV one more time. IDV must return `PASSED` with no pending knowledge-based authentication (KBA).
4. Lifecycle returns `ONBOARDED` from `POST /onboard/state` with `productName: IDV`. The mobile gateway uses this request for the app's Core onboarding state.

### Core with standalone CB+ membership

The `cbplus-membership` fixture returns `coreOnboarded: true` and `membership: active` after these steps.

1. Complete and verify Core onboarding.
2. Read the client ID. Link the sandbox bank through BV3. Wait for the bank to reach `COMPLETE`.
3. Use Wallet `POST /fund/generate-esign-doc` with `Api-Version: 3` to find the checking account and create its authorization. Use `POST /v2/fund/bv-ach/accounts` to register that account as an ACH fund and sign the authorization.
4. Use Subscription API `GET /onboard/cbp/first-fee-date` to calculate the first fee date for a weekly test schedule. Use the returned date and Wallet fund ID in `POST /onboard/cbp/subscribe/v3` with `entryPoint: STANDALONE`. The service signs the membership agreements and schedules the fee.
5. Use Subscription Platform `GET /subscription/status` to confirm `CB-Plus` and `ACTIVE`.

The fixture uses manual paycheck scheduling and a sandbox funding method. Its calls cover Core onboarding and membership enrollment.

### Staging credentials

The server reads `staging-qa-ml-karateAPI-automated-test` from AWS Secrets Manager when you execute a request. If you omit `AWS_PROFILE`, the AWS CLI uses its default credential chain. If the read returns `AccessDeniedException`, the server assumes the `staging-ml-karateAPI-automated-test` role and retries.

| Secret field | Use |
| --- | --- |
| `stagingauthclientid` | Auth client ID for signup |
| `stagingbv3apikey` | BV3 API key for standalone CB+ |
| `stagingbv3apisecret` | BV3 API secret for standalone CB+ |

Signup and password confirmation use the fixed QA password in [the auth module](services/auth.mjs).

## Inspect MCP traces

Open [History in the local playground](http://127.0.0.1:8787/#trace-history). Select **Open stderr log** and choose a saved MCP server log. The browser reads the log locally and skips other stderr lines. Select the trace ID to inspect its timeline and Laya scores.

After a request passes schema validation, the tool returns a `traceId` and writes one JSON trace to stderr. Match the ID in the result to the ID in the MCP client's server logs. The trace records the request result, each Laya checkpoint, each workflow operation, and each staging HTTP attempt.

- For a decision, inspect the checkpoint, model revision, eligible option IDs, scores, threshold, and outcome.
- For a staging request, inspect the operation ID, service, HTTP method, status, and duration. Compare the HTTP span with its workflow operation to find a failed state check after an HTTP success.
- For a rejected goal, inspect the intent validation span. Raw inputs, account identifiers, URLs, bodies, headers, and credential values stay outside the trace.

Pass saved server stderr to the report command. It groups request duration by mode, decision abstentions by checkpoint, and staging request duration by operation. Each group reports p95 in milliseconds. The first decision can include model startup time.

```sh
node loan-test-data/telemetry-report.mjs < path/to/server-stderr.log
```

Use the labeled model test below to check wrong accepted choices and supported requests that abstain.

## Operation sources

The transport sends requests to fixed staging addresses. The service modules define endpoint paths and check responses. The catalog defines the operation order and prerequisites for preview and execution. [Transport](staging.mjs) · [Services](services/) · [Catalog](catalog.mjs)

Karate supplies reference requests for each service, endpoint, and payload. The service source defines the HTTP contract. The fixture runs the calls that produce and verify the requested account state. The table records the revisions used for this implementation.

| Source | Revision | Contract |
| --- | --- | --- |
| `ml_karateAPI_automated_test` | `946eabe06d1936fbb0455cbcbeaf698755502561` | `@createNewUser`, `@endToEndCoreOnboarding`, `@verifyIDVV6Success`, and QA fixture values. Standalone CB+ uses `@cbpStandaloneOnboardBvOnly`, `@POSTBVACHGenerateEsignDoc`, `@addBVACHOneAccount`, `@GETFirstFeeDate`, and `@POSTCBPlusSubscribeV3`. |
| `auth-api` | `608f8ed64aa09f08a9f987c1ca325e9fcfb7b7b1` | Authorization, date of birth at signup, and the returned user ID |
| `auth-web-react` | `b736eae728352a86fb9e35335de047b15914656d` | Signup through Auth Web |
| `mobile-app` | `154a8dcd7f6f6b93fa172ffa6e8e82ededc254dd` | Signup, token exchange, Core onboarding, and standalone CB+ manual schedule and subscription |
| `mobile-api` | `45fcea11c9187f502532c4358e5564c6e033fd36` | Phone verification, Core state and IDV, Wallet funding, and CB+ service routes |
| `subscriptionapi` | `d22bd0fedf9260867f490184a08db730d4023c6c` | Lite subscription, IDV agreements, and standalone CB+ fee schedule and enrollment |
| `subscription-platform` | `86b30ee6041a8b302afc7cc5e418743d1a18d097` | Active CB+ membership status |
| `walletapi` | `b79c94209ec347a8cf9f3b82fc1fb6d21df4b79e` | V3 bank authorization and V2 ACH fund registration |
| `bv3` | `f2c13838be8d2e3acf9e0e7209a65a46ab6327f9` | ACH linking and bank status |
| `userapi` | `0fad51b3cbe30de4c1ecd130bb013602e33c30c7` | User creation, phone verification, and client ID |
| `lifecycle` | `b18cb7457eefb09f4d8de7301fb2e7e2dba34da3` | Core IDV prerequisites, SSN availability, agreement checks, and the `ONBOARDED` state |
| `underwritingapi` | `cbe90eeb80123ac743aca3ec4cc0e5063484187c` | Stored consent requirement for the new IDV evaluator |
| `mfaapi` | `e3864d675a01d23a3b9019edbc85c31bb7cfe52d` | MFA session and challenge creation |

### Endpoint history

These dates come from the commits that added or replaced the routes for the supported fixtures.

| Operation | Date and commit | Route used by the fixture |
| --- | --- | --- |
| Generate onboarding agreements | 2022-04-05 `84187a67` added V2 after V1 from 2019-08-07 `ce4f5d39`. | `POST /v2/onboard/esign` |
| Add an ACH fund | 2024-11-22 `721330e1e` added the V2 BV account registration. | `POST /v2/fund/bv-ach/accounts` |
| Enroll in standalone CB+ | 2025-03-17 `a8bd7792` added CB+ subscription V3. | `POST /onboard/cbp/subscribe/v3` |
| Start Plaid linking | 2025-05-05 `727f034cc` added the versioned POST after the GET from 2021-04-14 `90f1f4c60`. | `POST /v1/linking/initiate` |
| Read CB+ membership | 2026-03-09 `185eeb1` added the Subscription Platform status lookup. | `GET /subscription/status` |
| Generate the Wallet ACH agreement | 2026-07-24 `ffb9c474a` added V3 at the same path with the `Api-Version` header. | `POST /fund/generate-esign-doc` |
| Calculate the first standalone fee date | 2026-09-24 `ed76e554` added a preview for a manual paycheck schedule. | `GET /onboard/cbp/first-fee-date` |
| Complete Core IDV | 2026-11-20 `b18cb745` added `/v1/identity-verifications`, after V6 from 2024-08-20 `f28e6e86`. The new route returned an Underwriting HTTP 400 for the fixture. | `POST /verify/v6/idv` |

Lifecycle removed the V7 backend route on 2026-09-07 `4375577f`. The new IDV evaluator requires a stored consent record. The fixture uses the Core IDV route that passed staging with the approved inputs.

Subscription API signs IDV agreements through `POST /v1/onboard/esign/sign`. It also creates standalone CB+ memberships. Subscription Platform writes the `MEM01` plan and reads CB+ membership status.

## Diagrams

- See the MCP server, the playground, and their trace output in the [architecture diagram](diagrams/architecture.svg).
- Follow an MCP call through fixture selection, preview or execution, and trace output in the [request sequence](diagrams/sequence.svg).

Edit the diagrams in the [OpenFlowKit document](diagrams/loan-test-data.openflow.json).

## Tests

Run the offline tests from the repository root. The tests cover stdio negotiation, fixture previews, and failure handling. They also check cancellation during AWS setup and between operations. The account creation tests use synthetic HTTP responses.

```sh
npm --prefix loan-test-data test
```

To test the pinned Laya model through MCP, run the preview tests with the model enabled.

```sh
LOAN_TEST_DATA_MODEL_TEST=1 npm --prefix loan-test-data test
```

Use the model evaluation procedure when you train or compare a Laya model. [ADR 0001](adr/0001-laya-model-evaluation.md)
