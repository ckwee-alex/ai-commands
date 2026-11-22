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

## Create a staging account

1. Start the approved staging AWS session. Set `AWS_PROFILE` for the server if you use a named profile. Configure the AWS region for the secret. Install the AWS CLI and add it to the server's PATH.
2. Set these variables in the server environment. Use the approved values from the QA fixture configuration.

   | Variable | Value |
   | --- | --- |
   | `LOAN_QA_EMAIL_DOMAIN` | Domain for generated QA email addresses |
   | `LOAN_QA_PHONE` | Approved staging test phone number, ten digits |
   | `LOAN_QA_PHONE_CODE` | Approved staging verification code |

3. Set `execute` to `true` in the tool arguments. Allow up to five minutes for the request in your MCP client.
4. Use the returned QA email and user ID for the journey. If a request fails, use the operation and completed steps to inspect the account. Check the effect of an unconfirmed write before you try again. For signup, search by the generated email.

If CB+ requires standalone onboarding for a Texas application, the server returns `new_texas_flow`. The pending application exists at this point. Use the returned user ID to find it.

### Staging credentials

The server reads `staging-qa-ml-karateAPI-automated-test` from AWS Secrets Manager when you execute a request. If you omit `AWS_PROFILE`, the AWS CLI uses its default credential chain. If the read returns `AccessDeniedException`, the server assumes the `staging-ml-karateAPI-automated-test` role and retries.

| Secret field | Use |
| --- | --- |
| `stagingauthclientid` | Auth client ID for signup |
| `stagingbv3apikey` | BV3 API key |
| `stagingbv3apisecret` | BV3 API secret |
| `stagingbveapikey` | Bank enrichment info authorization |

Signup and password confirmation use the fixed QA password in [the auth module](services/auth.mjs).

## Operation sources

The server calls the fixed staging addresses in [the transport module](staging.mjs). [The service modules](services/) define endpoint paths and check responses. [The catalog](catalog.mjs) defines the order, prerequisites, and address branches. Preview and execution use the same rules to select operations.

Karate describes the test fixture and its operation order. Service source defines the HTTP contracts and branches that depend on service configuration. The table records the revisions used for this implementation.

| Source | Revision | Contract |
| --- | --- | --- |
| `ml_karateAPI_automated_test` | `3f33031a811caa6b1a1c81e4152a50c017623d1d` | `@generateActiveCbpUser` and `@generateActiveCbpTXUser`, Core onboarding, investment onboarding, ACH linking, and test income |
| `cbplus` | `9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476` | Application, eligibility, ancillary, and withdrawal |
| `loan` | `588a79840138f5c6af7c1a0aa110c39a99ca0a12` | Active-loan read |
| `subscriptionapi` | `d22bd0fedf9260867f490184a08db730d4023c6c` | E-sign and membership status |
| `bv3` | `f2c13838be8d2e3acf9e0e7209a65a46ab6327f9` | ACH linking, bank status, and test transaction |
| `userapi` | `0fad51b3cbe30de4c1ecd130bb013602e33c30c7` | Verified address update |

## Diagrams

- See how the server, model, and staging services connect in the [architecture diagram](diagrams/architecture.svg).
- Follow preview and account creation in the [sequence diagram](diagrams/sequence.svg).
- Edit both diagrams in the [OpenFlowKit document](diagrams/loan-test-data.openflow.json).

## Tests

Run the offline tests from the repository root. The tests cover previews without a staging connection, account creation with synthetic HTTP responses, and failure handling.

```sh
npm --prefix loan-test-data test
```

To test the pinned Laya model through MCP, run the preview tests with the model enabled.

```sh
LOAN_TEST_DATA_MODEL_TEST=1 npm --prefix loan-test-data test
```
