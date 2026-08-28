# Claude Code adapter

Implement the requested change:

{{userRequest}}

When `{{planPath}}` is non-empty, use that markdown plan as the specification. Keep Claude Code Agent Teams disabled for implementation.

# Approved-plan tracking

Plan: `{{planPath}}`
Plan directory: `{{planDir}}`
Implementation log: `{{implementationLogPath}}`
Lifecycle metadata: `{{metaPath}}`

When implementing from a plan, record meaningful step, PR, and verification progress in the implementation log—not in metadata:

`python3 {{commandsHome}}/claude_runner.py patch-log --plan '{{planPath}}' --json '{"step":"status"}'`
