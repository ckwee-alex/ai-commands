# Credit Builder Loan entry points

The screenshots show Android staging build `7.165.0`. The previews use sample data.

## Entry point index

| Tab | Screen → control | Journey | Conditions |
| --- | --- | --- | --- |
| Accounts | Quick actions → **Build Credit**<br>![Accounts quick actions with Build Credit circled in red](screenshots/accounts-build-credit.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | With `ob_accounts_revamp_v3` set to `variant_c`, **Build Credit** is the fourth quick action. Other Accounts V3 treatments show **Add account** in that slot. |
| Accounts | Credit & debt → **Credit Builder Loan**<br>![Accounts Credit & debt section with Credit Builder Loan circled in red](screenshots/accounts-credit-builder-loan.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[Before the tap (step 3)](#credit-builder-loan-before-tap-credit-and-debt)</li><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | Variant C puts Credit Builder Loan and Instacash before linked accounts. |
| Menu | Credit Builder Plus → **Credit Builder Loan**<br>![Credit Builder Plus dashboard with Credit Builder Loan circled in red](screenshots/membership-credit-builder-loan.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[Before the tap (step 4)](#credit-builder-loan-before-tap-membership-dashboard)</li><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | With a suspended membership and no active loan, the row opens membership payment recovery. |
| Menu | Accounts section → **Loans history**<br>![Menu Accounts section with Loans history circled in red](screenshots/menu-loans-history.png) | [Loans history](#loans-history) | |
| Discover | For You → Prequalified card → **Get started**<br>![Prequalified Discover card with Get started circled in red](screenshots/prequalify-discover-card.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[Before the tap (step 1)](#credit-builder-loan-before-tap-discover-card)</li><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | The card shows **Get started** when the cached or returned result is `qualified: true`. [Card behavior](endpoints/cbplus-prequalify.md#discover-prequalified-card) |
| Discover | For You → Prequalification widget → **Let's get started** or **Complete application**<br>![Discover widget variant A preview with Let's get started circled in red](previews/discover-prequalification-widget-a.png)<br>![Discover widget variant B preview with Complete application circled in red](previews/discover-prequalification-widget-b.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[Before the tap (step 2)](#credit-builder-loan-before-tap-discover-widget)</li><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | The widget needs an active widget response and no active Credit Builder Loan. |
| Marketplace | Products & Offers → Build Credit → **Apply** on the Credit Builder Plus Loan card<br>![Marketplace Credit Builder Plus Loan card preview with Apply circled in red](previews/marketplace-credit-builder-plus.png) | [Credit Builder Loan](#credit-builder-loan)<ul><li>[On tap](#credit-builder-loan-on-tap)</li></ul> | The card requires no active Credit Builder Loan and a credit score below 700. |

## Credit Builder Loan

The table lists calls to `cbplus` and `loan`. On entry, the app also checks membership status in parallel with the first two requests. [App entry logic][mobile-app-entry]

| User Journey | Description | Downstream Endpoints |
| --- | --- | --- |
| <a name="credit-builder-loan-on-tap"></a>On tap | <ol><li>The app gets the application flow.</li><li>The app checks for active loans.</li></ol> | <ol><li>`cbplus` [`GET /v2/application/{userId}/flow`][cbplus-flow]</li><li>`loan` [`GET /user/{userId}/active-loans/v2`][loan-active]</li></ol> |
| When the user has an active loan | <ol><li>The app loads the loan dashboard.</li><li>The redesigned loan dashboard comes into focus.</li></ol> | <ol><li>`loan` [`GET /loan/{loanId}/loan-detail`][loan-details]<br>[`GET /v2/loan/{loanId}/loan-details`][loan-details-v2]<br>[`GET /v2/loan/{loanId}/status-banner`][loan-banner]</li><li>`loan` [`GET /loan/{loanId}/payment-history`][loan-payment-history]</li></ol> |
| When the user has no active loan | <ol><li>If the user has no membership suspension and `cbp_past_borrower_dashboard_rollout` is on, the app requests prequalification and loan history in parallel. With the flag off, the app starts the loan application flow and skips both requests.</li><li>If the app enters `CBL06`, it checks prerequisites and looks for a pending application.</li></ol> | `cbplus`<ol><li>[`POST /qualification/{userId}/prequalify`][cbplus-prequalify]</li><li>[`POST /user/{userId}/cbplus/cure-route-eligibility`][cbplus-cure]<br>[`GET /user/{userId}/latest-application-status`][cbplus-application-status]</li></ol>`loan`<ol><li>[`GET /loan-history/user/{userId}`][loan-history]</li></ol> |
| Past-borrower dashboard button tap | <ol><li>The app refreshes linked bank accounts. It then requests prequalification for [**What’s next**](endpoints/cbplus-prequalify.md#whats-next-sheet). The `CBL05` flow stops before either request.</li></ol> | <ol><li>`cbplus` [`POST /qualification/{userId}/prequalify`][cbplus-prequalify]</li></ol> |
| Before the tap | <ol><li><a name="credit-builder-loan-before-tap-discover-card"></a>The prequalified Discover card uses a fresh cached result when available. The query treats results as fresh for 15 minutes. On initial load without a cached result, the card requests prequalification.</li><li><a name="credit-builder-loan-before-tap-discover-widget"></a>The Discover prequalification widget requests its display data.</li><li><a name="credit-builder-loan-before-tap-credit-and-debt"></a>Accounts can request active loans when it displays Credit & debt.</li><li><a name="credit-builder-loan-before-tap-membership-dashboard"></a>The Credit Builder Plus dashboard can request loan details when it has an active loan ID.</li></ol> | <ol><li>`cbplus` [`POST /qualification/{userId}/prequalify`][cbplus-prequalify]</li><li>`cbplus` [`GET /users/{userId}/qualification-widget`][cbplus-widget]</li><li>`loan` [`GET /user/{userId}/active-loans/v2`][loan-active]</li><li>`loan` [`GET /v2/loan/{loanId}/loan-details`][loan-details-v2]</li></ol> |

### Endpoint details

- [CBPlus prequalification](endpoints/cbplus-prequalify.md) covers the decision and its effect on Discover and the past-borrower dashboard.
- [Lite onboarding bank link](endpoints/cbplus-prequalify.md#lite-onboarding-bank-link) shows which actions start or skip the background request.

## Lite onboarding bank link

| User Journey | Description | Downstream Endpoints |
| --- | --- | --- |
| Complete the bank link | <ol><li>After a successful bank link, including Plaid Layer, the app requests prequalification in the background. Onboarding continues while the app records the result or request failure in analytics.</li></ol> | <ol><li>`cbplus` [`POST /qualification/{userId}/prequalify`](endpoints/cbplus-prequalify.md#lite-onboarding-bank-link)</li></ol> |
| Continue without a bank link | The app skips prequalification when the user confirms **Skip for now**, including after a bank-link error, or declines the Plaid Layer bank link. | |

## Loans history

| User Journey | Description | Downstream Endpoints |
| --- | --- | --- |
| On tap | <ol><li>The app requests loan history before it opens the list.</li></ol> | <ol><li>`loan` [`GET /loan-history/user/{userId}`][loan-history]</li></ol> |

## Repository revisions

| Repository | Revision |
| --- | --- |
| `mobile-app` | [`8e67e85ff3a`][mobile-app-revision] |
| `mobile-api` | [`45fcea11c9`][mobile-api-revision] |
| `loan` | [`588a79840`][loan-revision] |
| `cbplus` | [`9cfe1ca82`][cbplus-revision] |

[mobile-app-entry]: https://github.com/MoneyLion/mobile-app/blob/8e67e85ff3a968a7a70c8c72aaf7e9dfa7f36f13/app/modules/loan/src/loanSagas.ts#L124-L198
[mobile-app-revision]: https://github.com/MoneyLion/mobile-app/commit/8e67e85ff3a968a7a70c8c72aaf7e9dfa7f36f13
[mobile-api-revision]: https://github.com/MoneyLion/mobile-api/commit/45fcea11c9187f502532c4358e5564c6e033fd36
[loan-revision]: https://github.com/MoneyLion/loan/commit/588a79840138f5c6af7c1a0aa110c39a99ca0a12
[cbplus-revision]: https://github.com/MoneyLion/cbplus/commit/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476
[loan-active]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/LoanController.java#L142
[cbplus-flow]: https://github.com/MoneyLion/cbplus/blob/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476/src/main/java/com/moneylion/cbplus/api/controller/LoanApplicationController.java#L740
[loan-details]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/LoanController.java#L191
[loan-details-v2]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/LoanController.java#L232
[loan-banner]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/LoanController.java#L269
[loan-payment-history]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/LoanPaymentHistoryController.java#L39
[cbplus-cure]: https://github.com/MoneyLion/cbplus/blob/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476/src/main/java/com/moneylion/cbplus/api/controller/LoanEligibilityController.java#L142
[cbplus-application-status]: https://github.com/MoneyLion/cbplus/blob/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476/src/main/java/com/moneylion/cbplus/api/controller/LoanApplicationController.java#L57
[cbplus-prequalify]: https://github.com/MoneyLion/cbplus/blob/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476/src/main/java/com/moneylion/cbplus/api/controller/LoanQualificationController.java#L194
[cbplus-widget]: https://github.com/MoneyLion/cbplus/blob/9cfe1ca82fe8ba01a29a7299bf69bc1ec983a476/src/main/java/com/moneylion/cbplus/api/controller/LoanRiskDecisionController.java#L130
[loan-history]: https://github.com/MoneyLion/loan/blob/588a79840138f5c6af7c1a0aa110c39a99ca0a12/src/main/java/com/moneylion/loan/api/controller/UserLoanHistoryController.java#L35
