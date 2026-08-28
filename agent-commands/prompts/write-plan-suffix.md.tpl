# Approved implementation plan

Implement the approved plan at: **{{planPath}}**

Plan store directory: **{{planDir}}**

## Implementation tracking (mandatory when `--plan` is set)

Record PR URLs, merge status, step gates, and verification notes in **{{implementationLogPath}}** — not in `meta.json`.

- `meta.json` (`{{metaPath}}`) is lifecycle-only (`ticketId`, `repoRoot`, `branch`, `store`, `updatedAt`) and is refreshed by `agent-plan`.
- After meaningful progress (PR opened/merged, step completed, verification run), merge updates into the implementation log:

```bash
python3 ~/Documents/ai-commands/agent-commands/plan_store.py patch-implementation-log \
  --plan '{{planPath}}' \
  --json '{"step1Status":"merged-pr-1234-2026-08-27","pr1234":"https://github.com/..."}'
```

Use flat keys for simple fields; nest objects only when the data is naturally grouped (e.g. `step1TestCounts`). Read the existing file first and preserve unrelated keys.
