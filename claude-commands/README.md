# claude-commands

Claude Code adapter in `~/Documents/ai-commands`, with persistent planning artifacts, concise output, model/effort routing, and Orca implementation handoff.

## Setup

Add this to `~/.zshrc`:

```zsh
[[ -f "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh" ]] && source "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh"
```

Reload the shell:

```zsh
source ~/.zshrc
```

## Commands

| Command | Defaults |
|---|---|
| `claude-plan` | Sonnet, high effort, auto mode; Agent Teams enabled for research only |
| `claude-write` | Sonnet, medium effort, auto mode |
| `claude-review` | Opus, high effort, plan mode (read-only) |
| `claude-handoff` | Spawn approved implementation in Orca |
| `claude-plan-status` | Inspect local plan lifecycle |

Examples:

```zsh
claude-plan --ticket LOAN-12345 "Plan the requested change"
claude-plan --ticket LOAN-12345 --prompt="-prompt beginning with a dash"
claude-write "Implement the endpoint"
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-handoff --runner agent LOAN-12345
claude-plan-status LOAN-12345
```

Both `claude-commands` and `agent-commands` use
`~/Documents/ai-commands/workflow/plans/<TICKET>/`. Set `AI_WORKFLOW_HOME` to move the
shared rules and plan store for both adapters.

Canonical planning, implementation, and review rules live under
`~/Documents/ai-commands/workflow/house-rules/`. Claude-specific orchestration remains in
this directory's prompt templates.

`plan.html` is generated from `plan.md` by `~/Documents/ai-commands/workflow/render_plan.py`,
which inlines `report-style.css`. The markdown is the only authored artifact; regenerate the
HTML with `python3 ~/Documents/ai-commands/workflow/render_plan.py --plan <plan.md>`.

Put command options before positional prompt text. Use `--prompt="-text"` when
prompt text begins with a dash.

Approved-plan handoffs target the repository recorded in the plan's `meta.json`,
not whichever Orca worktree happens to be active. Handoff starts `claude-write`
by default; use `--runner agent` to start `agent-write`.

## Tests

```zsh
python3 ~/Documents/ai-commands/claude-commands/test_claude_runner.py
```

## Token controls

- Global output style: `Concise`
- Automatic compaction: `auto` for plan, write, and review. The 100k floor compacted
  so early that a session thrashed after its first file read, blocking terminal input
  for minutes and discarding research context mid-plan. Override with
  `CLAUDE_AUTOCOMPACT` (`auto`, or `100k`-`1m`).
- MCP tool search: `ENABLE_TOOL_SEARCH=auto:5`
- Separate planning, implementation, and review sessions
- Prompt artifacts provide cross-phase context instead of conversation replay
- Agent Teams (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`) for `claude-plan` only; write/review force the flag off
- Stream/print mode cannot spawn teammates; use an interactive TTY for team planning

Overrides:

```zsh
export CLAUDE_PLAN_MODEL=sonnet
export CLAUDE_PLAN_EFFORT=high
export CLAUDE_WRITE_MODEL=sonnet
export CLAUDE_WRITE_EFFORT=medium
export CLAUDE_REVIEW_MODEL=opus
export CLAUDE_REVIEW_EFFORT=high
export CLAUDE_AUTOCOMPACT=auto
export CLAUDE_PERMISSION_MODE=auto
```

Plan and write run in `auto` mode so the safety classifier approves routine research
commands instead of stalling on prompts like `find -exec`; `acceptEdits` covers file
edits but not Bash. Deny rules are still evaluated before the classifier, so managed
settings continue to block destructive commands. Review stays in read-only `plan` mode.

Set `CLAUDE_COMMANDS_FORCE_STREAM=1` for non-interactive stream-json mode.
Stream-mode runs write logs beside their plan, or under
`~/Documents/ai-commands/claude-commands/logs/` when no plan is involved. Set
`CLAUDE_COMMANDS_DEBUG=1` to print the generated Claude CLI arguments with the
large system prompt redacted.
