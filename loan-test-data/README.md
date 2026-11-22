# Loan test data

Use this local MCP server to create a fresh CB+ CBL06 member on staging. The member has an active membership and no active loan. Request the default California address or an address in Texas.

## Set up the server

1. Install Node.js 22 or later.
2. From the repository root, run `npm --prefix loan-test-data ci`.
3. Register a local stdio server in your MCP client. Set the command to `node` and set the sole argument to the absolute path of `loan-test-data/server.mjs`. Use the absolute path to Node if the client has a limited PATH.
4. Call `create_loan_test_data` with a description of the account. The default returns a preview. The first supported request downloads about 1.7 GB of Laya weights.

```json
{
  "description": "Create a fresh CB+ member with no active loan in Texas"
}
```

## Open the Laya playground

Install Node.js and the dependencies as described in steps 1 and 2 of [Set up the server](#set-up-the-server). From the repository root, start the playground.

```sh
node loan-test-data/playground.mjs
```

Open [the local playground](http://127.0.0.1:8787). Select **Inference** and run a decision to see the option scores, model load time, inference time, and input token count. Change the threshold to see when the decision abstains. Use **Export JSON** to save the run history. That history omits the state and question.

### View live telemetry

Open [Observability](http://127.0.0.1:8787/#observability) to see the current inference stage and recent results from the local playground server. Keep it open in another browser tab to watch a run. Select a request to see its timeline, scores, and the threshold for that run. The trace identifies options by position, such as `option-1`.

The playground server keeps the last 50 finished traces in memory. A restart clears them.

The playground runs one decision at a time. If you see **A decision is already running** (HTTP 409), wait for the active run to finish and try again.

## Create a staging account

1. Start the approved staging AWS session. Pass its profile to the server as `AWS_PROFILE` and configure its AWS region. Install the AWS CLI and make it available on the server's PATH.
2. Set these variables in the server environment. Use the approved values from the QA fixture configuration.

   | Variable | Value |
   | --- | --- |
   | `LOAN_QA_EMAIL_DOMAIN` | Domain for generated QA email addresses |
   | `LOAN_QA_PHONE` | Approved staging test phone number, ten digits |
   | `LOAN_QA_PHONE_CODE` | Approved staging verification code |

3. Set `execute` to `true` in the tool arguments. Allow up to five minutes for the request in your MCP client.
4. Use the returned QA email and user ID for the journey. If a request fails, use the operation and completed steps to inspect the account. Check the effect of an unconfirmed write before you try again. For signup, search by the generated email.

## Inspect MCP traces

Open [Observability in the local playground](http://127.0.0.1:8787/#observability). Select **Open stderr log** and choose a saved MCP server log. The browser reads the log locally and skips other stderr lines. Select a request to inspect its timeline and Laya scores.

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

The server calls the fixed staging service addresses directly. Laya selects the address for the current workflow. Each later operation runs when its prerequisites pass. Karate supplies the reference fixture and test payloads.

| Source | Revision | Contract |
| --- | --- | --- |
| `ml_karateAPI_automated_test` | `108842573fdea99bd8b566fe78b483b8913b5d54` | `@generateActiveCbpUser` and `@generateActiveCbpTXUser`, Core onboarding, investment onboarding, ACH linking, and test income |
| `cbplus` | `9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476` | Application, eligibility, ancillary, and withdrawal |
| `loan` | `588a79840138f5c6af7c1a0aa110c39a99ca0a12` | Active-loan read |
| `subscriptionapi` | `d22bd0fedf9260867f490184a08db730d4023c6c` | E-sign and membership status |
| `bv3` | `f2c13838be8d2e3acf9e0e7209a65a46ab6327f9` | ACH linking, bank status, and test transaction |
| `userapi` | `0fad51b3cbe30de4c1ecd130bb013602e33c30c7` | Verified address update |

## Tests

Run the offline tests. The tests use synthetic HTTP responses.

```sh
npm --prefix loan-test-data test
```

To test the pinned Laya model through MCP, run the preview tests with the model enabled.

```sh
LOAN_TEST_DATA_MODEL_TEST=1 npm --prefix loan-test-data test
```
