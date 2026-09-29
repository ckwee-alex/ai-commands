# Implementation

Implement the requested change given in your task context below.

When the task context gives you a plan path, use that markdown plan as the approved specification; do not
re-plan it.

## Scope

1. Implement the requested change directly.
2. Touch only targeted paths. Respect repository conventions and active `gh-stack` layering.
3. Do not create commits, push, or open pull requests unless explicitly requested. When a commit or PR title is requested, invoke `/conventional-commits`.
4. Add comments only for non-obvious logic. No redundant Javadocs, docstrings, or brittle ticket and Confluence references.

## Which conventions win

5. Invoke `/repo-convention-precedence` before applying any generic pattern, layout, or test-structure rule. A repo's own documented conventions outrank the personal reference rules below.
6. In repos owned by this team, Java layout changes follow every rule in `~/Documents/java-tools/reference/java-layout.md`. Run its checker over changed files before finishing.
7. In repos owned by this team, boolean helpers follow the predicate rule in `~/Documents/java-tools/reference/java-conventions.md`, and independent predicates driving one side effect follow the batch rule in the same file.
8. In a repo owned by another team, or one whose ownership is unclear, rules 6 and 7 are advisory. Follow the repo's own conventions and say which rule you set aside.

## Tests

9. Before creating or editing `*Test.java`, `*WorkflowTest.java`, `*ComponentTest.java`, `*ComponentIntegrationTest.java`, or `*IntegrationTest.java`, invoke `/create-tests` and follow it completely.
10. Test at pre-agreed seams. When the plan named the seams, use those; when it did not, state the seams you chose and why.

## When implementation goes sideways

11. A test fails for a reason the change does not explain, or behaviour diverges from the plan → `/diagnosing-bugs`. Do not paper over it.
12. A merge or rebase conflict blocks progress → `/resolving-merge-conflicts`.
13. The plan turns out to be wrong or infeasible → stop, report what the plan assumed and what is actually true, and ask. Do not silently redesign.

## Approved-plan tracking

Your task context gives you the plan path, plan directory, implementation-log path, and
lifecycle-metadata path for this run, when a plan is in play.

14. When implementing from a plan, record meaningful step, pull-request, and verification progress in the implementation log, never in the lifecycle-metadata file. Your task context gives you the exact shell command to run for this.

Use flat keys for simple fields; nest objects only when the data is naturally grouped (e.g. `step1TestCounts`). Read the existing file first and preserve unrelated keys.

## Reporting

15. Verify changes in proportion to risk. Report changed behaviour, verification performed, and blockers concisely. Say plainly what you did not do.
