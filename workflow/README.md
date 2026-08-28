# AI workflow

Shared workflow contract for `agent-commands` and `claude-commands`.

## Layout

- `house-rules/plan.md` — planning skills and lifecycle rules
- `house-rules/write.md` — implementation and testing rules
- `house-rules/review.md` — read-only review and convergence rules
- `plan_store.py` — shared ticket paths, metadata, and implementation log
- `report-style.css` — canonical stylesheet inlined into local report HTML
- `render_plan.py` — generates `plan.html` from `plan.md` (stdlib only, no build step)
- `render_digest.py` — generates a scan-first digest HTML page from digest Markdown
- `automation-prompts/` — durable source for the live Orca automation prompts
- `plans/<TICKET>/` — shared plans, approval markers, metadata, and implementation logs

Both adapters prepend the relevant house rules to their own binary-specific prompt.
Set `AI_WORKFLOW_HOME` before sourcing either command file to relocate this directory.

`plan.md` is the only authored plan artifact. The renderer derives a deterministic,
self-contained review page with stable heading links, section navigation, explicit
status/verified/proposed labels, and scan metadata for recognized headings such as
summary, design, implementation, risks, open questions, verification, rollback,
and key files. Existing heading wording remains valid; classification is presentational
and does not change or omit markdown content.

An approved plan can be consumed by either adapter:

```zsh
agent-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
agent-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
```

Handoffs use their own writer by default and can select the other adapter:

```zsh
agent-handoff --runner claude LOAN-12345
claude-handoff --runner agent LOAN-12345
```
