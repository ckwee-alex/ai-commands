# Delegated implementation

1. Use the Agent tool to give the approved plan to the `implementer` subagent. Include the full Task context block in the task message. The implementer makes all code changes.
2. After the implementer reports back, read the approved plan and the full implementation diff. Include new files and check the test results.
3. Give that evidence to the advisor and ask it to check the changes against the plan. Send any fixes to the implementer. If the advisor is unavailable, report that.
4. Report the outcome, the tests, and any open issues. Create commits, push, or open a pull request only if the user asks.
