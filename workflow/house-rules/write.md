# Shared implementation rules

1. Invoke `/implement` and implement the requested change directly. Treat a supplied `plan.md` as the approved specification.
2. Use TDD at pre-agreed seams. Before creating or editing `*Test.java`, `*WorkflowTest.java`, `*ComponentTest.java`, `*ComponentIntegrationTest.java`, or `*IntegrationTest.java`, invoke `/create-tests` and follow it completely.
3. Touch only targeted paths and respect repository conventions and active `gh-stack` layering.
4. Do not create commits, push, or open pull requests unless explicitly requested.
5. Add comments only for non-obvious logic. Do not add redundant Javadocs, docstrings, or brittle ticket and Confluence references.
6. When Java layout changes, apply every rule in `~/Documents/java-tools/reference/java-layout.md` and run its checker over changed files before finishing.
7. Boolean helpers follow the predicate rule in `~/Documents/java-tools/reference/java-conventions.md`.
8. Independent predicates driving one side effect follow the batch rule in the same conventions file.
9. When implementing from a plan, record meaningful step, pull-request, and verification progress in `implementation-log.json` beside the plan, never in `meta.json`.
10. Verify changes in proportion to risk and report changed behavior, verification, and blockers concisely.
