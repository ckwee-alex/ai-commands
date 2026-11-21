# Credit Builder Loan prequalification

[Credit Builder Loan entry points](../mobile-loan-entry-points.md#entry-point-index)

## CBPlus endpoint behavior

`POST /qualification/{userId}/prequalify`

The path contains the user ID. The JSON body requires nonblank `source` and `mobileAppVersion` fields. The body can include `testValues` for underwriting tests.

CBPlus returns HTTP 200 with `responseCode: 1000` and `success: true` for a prequalification result. The response has a Boolean at `body.qualified`. The loan application flow makes the loan decision.

### Check order

1. CBPlus checks for an active loan. If the user has one, CBPlus starts a new check.
2. If the user has no active loan, CBPlus checks for a pending application. If it finds none, CBPlus checks the latest active Risk Decision Snapshot.
3. For a new check, CBPlus gets linked bank data and the user profile. If the profile has a Social Security number (SSN), CBPlus gets loan history for that SSN.
4. CBPlus runs the common rules. These include loan status, state, and prior identity verification. If the rules pass, CBPlus checks account status and type to select a bank account.
5. CBPlus checks the identity on the selected account when required. If the identity request succeeds without identity data, CBPlus checks for a GIACT report. It also checks for a GIACT report after specified errors if the identity request took 19 seconds or less.

### Decision table

CBPlus uses the snapshot's creation date. The active period includes day 0 through day 30 in New York local time.

| Scenario type | Condition | CBPlus behavior | Result |
| --- | --- | --- | --- |
| Happy Path | The common rules, bank selection rules, and bank identity check pass. | CBPlus records an `APPROVED` prequalification underwriting transaction. | HTTP 200, `qualified: true` |
| Sad Path | A common rule or bank selection rule fails, or the bank identity check gives no identity reference. | CBPlus stops the check and records a `REJECTED` prequalification underwriting transaction. | HTTP 200, `qualified: false` |
| Edge Case | The user has an active loan and a pending application or a snapshot in its active period. | The active loan prevents offer reuse. CBPlus starts a new check. A common rule checks the SSN loan history for an active Credit Builder Plus or MoneyLion Plus loan.<br><br>Unit tests verify that CBPlus skips both offer lookups. An integration test supplies a common rule failure and verifies `qualified: false` with a recent snapshot. | Result of the new check |
| Edge Case | The user has no active loan or pending application. The latest active snapshot is missing, is more than 30 days old, or has a future creation date. | CBPlus starts a new check. The date limit prevents reuse of an old or future snapshot.<br><br>Integration tests cover missing and expired snapshots. Tests with a fixed clock verify that day 0 and day 30 qualify for reuse. They also verify that day 31 and future dates cause a new check. | Result of the new check |
| Edge Case | The user profile has no SSN when CBPlus starts a new check. This can occur during Lite onboarding. | CBPlus uses an empty loan history. It skips the state, SSN blocklist, and LifeCycle identity verification rules. The bank identity check can still run.<br><br>Unit tests verify that a blank SSN skips the loan lookup and the three rules. | Result of the applicable checks |
| Alternate Path | The user has no active loan. They have a `PENDING` application or the latest `ACTIVE` snapshot is in its active period. | CBPlus uses the pending application if it exists. Otherwise, it uses the snapshot. It skips the new check and writes no underwriting transaction.<br><br>A new bank check can replace the underwriting ID on the paycheck schedule. If it changes the ID, the app can start manual paycheck entry. Integration tests verify that both reuse paths keep the schedule's underwriting ID. | HTTP 200, `qualified: true` |
| Alternate Path | The common and bank selection rules pass. The user has a paid-off Credit Builder Plus or MoneyLion Plus loan. | CBPlus skips the bank identity check and records `APPROVED`. | HTTP 200, `qualified: true` |
| Alternate Path | The common and bank selection rules pass. The selected account is a MoneyLion digital bank account, and the configuration allows the exception. | CBPlus skips the bank identity check and records `APPROVED`. | HTTP 200, `qualified: true` |
| Exception / System Failure | CBPlus catches a `BusinessException`. This can occur when it cannot get active loans. | CBPlus records a `SYSTEM_ERROR` prequalification underwriting transaction. | HTTP 200, `qualified: false` if the write succeeds |
| Exception / System Failure | A required field is missing or blank. | CBPlus rejects the request before the checks start. | HTTP 400 |
| Exception / System Failure | An unexpected exception reaches the general exception handler. | CBPlus sends an error response. | HTTP 500 |

## Mobile journeys

The app uses `body.qualified` to decide what to show in Discover and on the past-borrower dashboard. Lite onboarding records the result in analytics and continues while the check runs.

The previews use sample data.

### Discover prequalified card

The card treats a cached result as fresh for 15 minutes. When the card loads with a fresh cached result, it can render without sending another prequalification request. [Discover query hook][discover-query]

| Given | When | Then | Screen |
| --- | --- | --- | --- |
| Discover → For You includes the prequalified card. The card has no previous result. | The card loads. | The app requests prequalification and shows a loading placeholder. | <img src="../previews/prequalify-discover-loading.png" width="230" alt="Discover card loading placeholder"> |
| The card has a fresh cached result or requests prequalification. | The cached result or response is `qualified: true`. | The card shows **Get started**. | <img src="../screenshots/prequalify-discover-card.png" width="230" alt="Discover card with Get started circled"><br>[Preview](../previews/discover-prequalified.png) |
| The card shows **Get started**. | The user taps the button. | The app starts the [shared loan entry](#credit-builder-loan-entry). That journey can request prequalification again. | |
| The card has a fresh cached result or requests prequalification. | The cached result or response is `qualified: false`. | The app hides the card. | |
| The card has no previous result. | The request fails. | The app hides the card. | |
| The card has a previous `true` result. | The app refreshes the result or the refresh fails. | The card stays visible while the app has the previous result. | |

### Credit Builder Loan entry

The [entry-point map](../mobile-loan-entry-points.md#entry-point-index) lists the controls that start this journey. The membership dashboard opens payment recovery directly if the membership is suspended and the user has no active loan.

| Given | When | Then | Screen |
| --- | --- | --- | --- |
| The user has no active Credit Builder Loan or membership suspension. `cbp_past_borrower_dashboard_rollout` is on. | The user taps **Build Credit**. The initial checks succeed. | The app requests loan history and prequalification in parallel. | <img src="../screenshots/accounts-build-credit.png" width="230" alt="Accounts with Build Credit circled"> |
| The user has an active Credit Builder Loan. | The app finds the loan during the initial checks. | The app opens the active-loan dashboard and skips prequalification at this step. | <img src="../screenshots/prequalify-active-loan.png" width="230" alt="Active Credit Builder Loan dashboard showing On track"> |
| The user has no active loan or membership suspension. `cbp_past_borrower_dashboard_rollout` is off. | The user taps **Build Credit**. The initial checks succeed. | The app opens the loan application flow and skips prequalification at this step. | <img src="../screenshots/prequalify-loan-intro.png" width="230" alt="Credit Builder Loan introduction with Build my credit today circled"> |
| Loan history includes a **Paid Off** loan. | The checks complete with `qualified: true`. | The past-borrower dashboard shows **Continue build credit**. | <img src="../screenshots/prequalify-past-borrower-qualified.png" width="230" alt="Dashboard with Continue build credit circled"><br>[Preview](../previews/prequalify-past-borrower-qualified.png) |
| Loan history includes a **Paid Off** loan. | The checks complete with `qualified: false`. CBPlus can also return this value after a system failure. | The past-borrower dashboard shows **Check eligibility**. | <img src="../previews/prequalify-past-borrower-check-eligibility.png" width="230" alt="Dashboard with Check eligibility circled"> |
| The app requests loan history and prequalification. | Either request fails, or the history has no **Paid Off** loan. | The app starts the loan application flow. | |

Either dashboard button starts the [What’s next check](#whats-next-sheet).

### What’s next sheet

| Given | When | Then | Screen |
| --- | --- | --- | --- |
| The past-borrower dashboard is open on a supported flow. | The user taps **Continue build credit** or **Check eligibility**. | The app refreshes linked bank accounts. After that request ends, the app requests prequalification again. | |
| The past-borrower dashboard is open on `CBL05`. | The user taps either dashboard button. | The app shows a generic error before either request. | <img src="../previews/prequalify-whats-next-error.png" width="230" alt="Error dialog with OK circled"> |
| The bank refresh succeeds. | Prequalification returns a Boolean. | The app updates the dashboard button and opens the sheet with the new result. | |
| The bank refresh succeeds. | The prequalification request fails. | The app opens the sheet with the previous result.<br><br>A mobile integration test supplies a request failure and verifies that the sheet uses the stored result. | |
| The bank refresh fails. | The prequalification request ends. | The app shows a generic error. | [Error dialog](../previews/prequalify-whats-next-error.png) |

| Given | When | Then | Screen |
| --- | --- | --- | --- |
| The user has a complete bank link. The result is `true` or the user relinked a bank during this dashboard visit. | The sheet opens. | The sheet shows **Proceed**. On `CBL02` or `CBL06`, this button starts the application without another prequalification request at that step. In a `CBL06` check, the app opened the loan offer. | <img src="../screenshots/prequalify-whats-next-proceed.png" width="230" alt="What’s next sheet with Proceed circled"><br>[Preview](../previews/prequalify-whats-next-proceed.png) |
| The bank link is incomplete, or the result is `false` and the user has not relinked a bank during this visit. | The sheet opens. | The sheet shows **Link my account**. This button starts bank linking. | <img src="../previews/prequalify-whats-next-link-account.png" width="230" alt="What’s next sheet with Link my account circled"> |
| The user starts bank linking from the sheet. | The attempt succeeds, fails, or the user cancels it. | The app refreshes bank accounts and requests prequalification again. If the bank refresh succeeds, the app reopens the sheet with the updated state. | |

### Lite onboarding bank link

See the [Lite onboarding journey in the entry-point map](../mobile-loan-entry-points.md#lite-onboarding-bank-link). The background check records the returned Boolean in onboarding analytics. A failed request records a failure. Onboarding continues in either case. [Lite onboarding saga][lite-prequalify]

| Given | When | Then | Screen |
| --- | --- | --- | --- |
| The Lite onboarding bank-link screen is open. | The user taps **Link your account** and completes the bank link. | The app requests prequalification in the background. Onboarding continues without waiting for the result. | <img src="../previews/prequalify-lite-link-account.png" width="230" alt="Lite bank-link screen with Link your account circled"> |
| The Lite onboarding bank-link screen is open. | The user taps **Maybe later**. The older layout shows **Not now**. | The app opens the **Are you sure?** confirmation. | <img src="../previews/prequalify-lite-maybe-later.png" width="230" alt="Lite bank-link controls with Maybe later circled"> |
| The **Are you sure?** confirmation is open. | The user taps **Skip for now**. | The app continues onboarding without a prequalification request. | <img src="../previews/prequalify-lite-skip-confirmation.png" width="230" alt="Bank-link confirmation with Skip for now circled"> |
| The user starts bank linking. | The bank link fails. | The app shows **Something went wrong**. Tapping **Skip for now** continues onboarding without a prequalification request. | <img src="../previews/prequalify-lite-bank-link-error.png" width="230" alt="Bank-link error with Skip for now circled"> |
| Lite onboarding uses Plaid Layer for bank linking. | The user completes or declines the bank link. | The app requests prequalification in the background after a completed link. If the user declines, onboarding continues without a prequalification request. | |

[discover-query]: https://github.com/MoneyLion/mobile-app/blob/8e67e85ff3a968a7a70c8c72aaf7e9dfa7f36f13/app/modules/loan/hooks/useCBPPrequalifyQuery.ts#L7-L30
[lite-prequalify]: https://github.com/MoneyLion/mobile-app/blob/8e67e85ff3a968a7a70c8c72aaf7e9dfa7f36f13/app/modules/onboardingThor/src/onboardingThorSagas.ts#L407-L431
