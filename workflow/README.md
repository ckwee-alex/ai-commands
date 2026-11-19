# Workflow

Plan storage, prompts, and lifecycle commands for [Claude Code](../claude-commands/README.md).

## System prompts

The runner passes `system-prompts/plan.md` and `system-prompts/write.md` verbatim to Claude via `--append-system-prompt`. Edit either file directly.

The ticket, plan paths, user request, and shell commands go in a **Task context** block in the user message. `plan_workflow.py` builds that block, runs the plan and write phases, and starts Orca handoff. `process_io.py` starts child processes, reads their output, and cleans up when they exit.

## Plan artifacts

| File | Audience | Use |
|------|----------|------|
| `plan.md` | Agent | Read the full plan, commands, and constraints. |
| `plan.html` | Reviewer | Read the overview. Use `/impl-plan-html` and update only the sections affected by changes to `plan.md`. |
| `.approved`, `meta.json`, `implementation-log.json` | Workflow | Record approval, plan metadata, and implementation progress. |

Keep verification, release tracking, and review logs in Markdown. Include `report-style.css` in the HTML. For the page layout, see the implementation plan and contents rail patterns in [HTML effectiveness](https://github.com/anthropics/html-effectiveness).

Plans live in the gitignored `plans/<TICKET>/` directory. Set `AI_WORKFLOW_HOME` to use another workflow directory with the same layout.

## Use an approved plan

```zsh
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
```

See [Review with Codex](../README.md#review-with-codex) to check the implementation against the plan.

## Automations

The [automation prompts](automation-prompts/) include session cleanup and the Confluence reader digest. The digest uses `render_digest.py` to generate HTML from its Markdown source.
