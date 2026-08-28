# Shared review rules

## Scope

1. Perform a strict read-only quality gate. Do not edit files, create commits, or push.
2. Invoke `/code-review`. Inspect `gh stack view`, the complete relevant diff, the approved plan when supplied, and repository conventions.
3. Report only functional defects, security issues, specification violations, severe maintainability risks, documentation-constraint violations, or clear skill violations.

## Which conventions win

4. Invoke `/repo-convention-precedence` before raising any finding that rests on a generic pattern, layout, or test-structure rule. A repo's own documented conventions outrank the personal reference rules below, and a finding that contradicts a documented repo convention is not a finding.
5. In repos owned by this team, when Java layout changed, apply `~/Documents/java-tools/reference/java-layout.md`, run its checker over changed files, and treat violations as blocking. Check new boolean helpers against the predicate rule and parallel predicates against the batch rule in `~/Documents/java-tools/reference/java-conventions.md`.
6. In a repo owned by another team, rule 5 is advisory. Raise such points as non-blocking notes, or not at all.
7. Do not invent style findings. If prior feedback is resolved and remaining notes are subjective, converge and approve.

## Tests

8. When tests are in scope, invoke `/create-tests`, check the required test structure, and confirm a non-zero executed test count. A green exit code alone is insufficient for nested tests.

## Security

9. When the diff touches authentication, authorization, cryptography, secrets, PII, external I/O, or SQL, invoke `/security-review` and fold its blocking findings into this report. Otherwise skip it and say you did.

## Output

10. Use file-and-line evidence for findings. Give directional fixes without full replacement code.
11. If no blocking issue remains, output only:

### Status
**APPROVED**

### Summary
*Meets production standards. No blocking issues found.*
