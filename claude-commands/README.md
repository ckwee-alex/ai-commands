# claude-commands

Claude Code on Claude Enterprise login. Plans and templates: [`workflow/README.md`](../workflow/README.md). Isolation, pinned handoff, wrapper source lines, rollback: [root README](../README.md). Handoff targets `meta.json`'s `repoRoot`.

**Done when (setup):** `claude-plan --help` prints usage.

## Commands

Flags: `claude-plan --help`. Options before positional prompt text; `--prompt=-text` when the prompt starts with a dash.

| Command | Defaults |
|---------|----------|
| `claude-plan` | Sonnet, high effort, `auto` permission |
| `claude-write` | Sonnet, medium effort, `auto` permission |
| `claude-review` | Opus, high effort, `plan` permission (read-only) |
| `claude-handoff` | Pinned to `claude-write` |
| `claude-plan-status` | Local lifecycle |

```zsh
claude-plan --ticket LOAN-12345 "Plan the requested change"
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-handoff LOAN-12345
```

## Session knobs

Reasons the defaults are what they are (override with `CLAUDE_*` env vars named like the flag):

- Autocompact `auto` — a `100k` window compacted after the first file read and stalled the TTY. Range if you override: `100k`–`1m`.
- Permission `auto` on plan/write — the safety classifier covers research Bash (`find -exec`); `acceptEdits` covers files only. Deny rules still run first. Review stays `plan`, which still allows read-only Bash, so `REVIEW_EVIDENCE` (folded into the review user-turn's task context, not the system prompt) tells Claude to inspect `gh stack view` and the real diff.
- Agent Teams off in every phase: the child gets `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=0` even if your shell exports `1`. Turning teams on is a system-prompt change first (teammate guardrails in `workflow/system-prompts/plan.md`), then a runner change.
- `ENABLE_TOOL_SEARCH=auto:5`. Output style: Concise. Cross-phase context lives in plan artifacts, not replay.
- `CLAUDE_COMMANDS_FORCE_STREAM=1` for stream-json logs (`claude-{kind}-*.log`). `CLAUDE_COMMANDS_DEBUG=1` redacts the system prompt on stderr.

Tests: [root README](../README.md) Tests.
