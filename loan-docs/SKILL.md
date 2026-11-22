---
name: document-mobile-loan-entry-points
description: Document a MoneyLion mobile control, an endpoint the app calls, or a screen that uses the response.
---

# Document mobile entry points and endpoints

Use the [Credit Builder Loan entry-point map](mobile-loan-entry-points.md) and the [CBPlus prequalification page](endpoints/cbplus-prequalify.md) as examples.

## Prepare an audit

1. Before tracing source, run `bash "$HOME/Documents/scripts/pull-all-projects.sh"` in its default mode. Check the results for `mobile-app`, `mobile-api`, `cbplus`, and `loan`. Include `ml_karateAPI_automated_test` when using QA fixtures.
2. Confirm each relevant checkout matches its refreshed remote `master` or `main`. The script uses `origin/develop` for the Karate repository. Record the revisions used. If a checkout was skipped or its pull failed, preserve local changes and report which source could not be verified against the latest branch.

## Trace the request

1. Confirm the HTTP method and path in the downstream controller.
2. Follow the call through each service to the app.
3. Identify the controls, account states, feature flags, and failures that start, skip, or repeat the call.
4. Follow the response to the screen or action that uses it.

## Update the map and endpoint page

- In the map, index controls by tab, screen, and label. Link each control to its journey and relevant steps. Link controls that use the same route to the same row. Give distinct flows their own sections.
- For each loan journey, use the columns **User Journey**, **Description**, and **Downstream Endpoints**. List `cbplus` before `loan`. Match endpoint numbers to step numbers.
- Record the app build and the repository revisions that show the behavior. Link to the controller at a fixed commit.
- Keep one detail page per endpoint. Link the journey to the detail page. Link the detail page back to the map. Apply format changes and link updates to all affected pages.
- Start the detail page with the service, HTTP method, path, inputs, and response. Use a decision table for conditions and outcomes. Use a sequence diagram when the order of interactions matters.
- List the applicable scenarios in this order.
  1. **Happy Path**
  2. **Sad Path**
  3. **Edge Case**
  4. **Alternate Path**
  5. **Exception / System Failure**
- Describe a negative business result, a system failure returned as a business result, and a failed request separately.
- Put each edge case's guard or recovery behavior beside its outcome. If a test explains the outcome, state its level, relevant input, and result.
- In app journeys, use **Given**, **When**, and **Then** for the initial state, event, and result. Use a **Screen** column for visible controls and states. Use fenced Gherkin for scenarios without a screen. End each journey at the handoff to the next flow.

## Verify on Android staging

1. Run the [Android staging launcher](../android-staging/README.md#run-the-launcher) in its default mode to open the latest published Android staging debug build from `master`.
2. If GitHub has no recent build details, run the launcher with `--list-builds`. Choose the highest build number in **Cached APKs**. Run the launcher with `--build NUMBER` to open that build. Report the GitHub lookup failure. Label any evidence from this run with the cached build number.
3. Confirm that the installed build matches the selected build. Record the version, build number, and build source. If neither launch succeeds, report the blocker before you use emulator evidence.

## Add images

- If you need a fresh staging CB+ member with no active loan, use the [loan test data MCP server](../loan-test-data/README.md). If the server cannot supply the requested state, run a matching QA fixture. Confirm the account state, Split treatment, and feed conditions before you capture the screen.
- Use the account's assigned Split treatment. Keep the shared Split Admin API key outside this workflow. Use the built-in test feed if the screen requires it.
- On the Android staging emulator, select **Phone**. Enter the approved QA verification code. Set and confirm the QA passcode if prompted. Select **Allow** at the notification prompt. If the emulator shows **Your session has expired**, enter the QA passcode again.
- Verify the action and the next screen. Follow a request trace for background calls. Use focused app tests for failures, delays, and states that staging cannot supply.
- Capture distinct controls and states, including loading, confirmation, and error states. Circle the control in red. Crop or redact account details. Add the image to its scenario row. Describe the visible state in its alt text. Reuse images for shared states.
- Save emulator images in `screenshots/`. If staging cannot show the state, render the app component with sample data. Save that image in `previews/`. Label sample images once on the page.

## Verify the pages

- Render the affected Markdown pages. Confirm that each image loads in its scenario row and that the red circle marks the stated control.
- Compare the request conditions and outcomes in the map and detail page with the source.
- Check each section, row, and step link. Use an authenticated GitHub client or a local checkout to verify private source links.
