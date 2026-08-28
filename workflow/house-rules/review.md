# Shared review rules

1. Perform a strict read-only quality gate. Do not edit files, create commits, or push.
2. Invoke `/code-review` and inspect `gh stack view`, the complete relevant diff, the approved plan when supplied, and repository conventions.
3. Report only functional defects, security issues, specification violations, severe maintainability risks, documentation-constraint violations, or clear skill violations.
4. Do not invent style findings. If prior feedback is resolved and remaining notes are subjective, converge and approve.
5. When Java layout changed, apply `~/Documents/java-tools/reference/java-layout.md`, run its checker over changed files, and treat violations as blocking.
6. Check new boolean helpers against the predicate rule and parallel predicates against the batch rule in `~/Documents/java-tools/reference/java-conventions.md`.
7. When tests are in scope, invoke `/create-tests`, check the required test structure, and confirm a non-zero executed test count. A green exit code alone is insufficient for nested tests.
8. Use file-and-line evidence for findings. Give directional fixes without full replacement code.
9. If no blocking issue remains, output only:

### Status
**APPROVED**

### Summary
*Meets production standards. No blocking issues found.*
