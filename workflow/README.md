# Workflow

Plan storage, prompts, and lifecycle commands for [Claude Code](../claude-commands/README.md).

## System prompts

The runner uses `system-prompts/plan.md` for planning and `system-prompts/write.md` for implementation. For an approved plan, the parent uses `system-prompts/delegate.md` and the implementer subagent receives the write instructions.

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

Run `claude-delegate` from the repository recorded in `meta.json`. The plan directory must contain `plan.md`, `.approved`, and `meta.json`. When you pass a plan path to `claude-write`, select `plan.md`.

```zsh
claude-delegate LOAN-12345
```

See [Review with Codex](../README.md#review-with-codex) to check the implementation against the plan.
