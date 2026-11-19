# claude-commands

These commands use the Claude Enterprise login. `claude-handoff` starts `claude-write` in the repository recorded in the plan's `meta.json`. See [setup and Codex review](../README.md) and [plan storage](../workflow/README.md).

## Commands

Run `claude-plan --help` to see the options. Put options before prompt text. If the prompt starts with a dash, use `--prompt=-text`.

| Command | Defaults |
|---------|----------|
| `claude-plan` | Opus 5.5, high effort, `auto` permission |
| `claude-write` | Sonnet 5.5, medium effort, `auto` permission |
| `claude-delegate TICKET` | Runs `claude-write` on the ticket plan. A Sonnet 5.5 `implementer` subagent uses medium effort and the Opus advisor. |
| `claude-handoff` | Starts `claude-write` in Orca. |
| `claude-plan-status` | Shows plan files, approval status, and logs. |

```zsh
claude-plan --ticket LOAN-12345 "Plan the requested change"
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-handoff LOAN-12345
claude-delegate LOAN-12345
```

Set `CLAUDE_DELEGATE_ADVISOR`, `CLAUDE_DELEGATE_MODEL`, or `CLAUDE_DELEGATE_EFFORT` to change the defaults.

## Session settings

- `CLAUDE_AUTOCOMPACT` defaults to `auto`. To set a fixed context limit, use a value from `100k` to `1m`.
- `CLAUDE_PERMISSION_MODE` defaults to `auto`. Claude checks deny rules before it applies the permission mode.
- The runner pins `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=0` for every Claude session.
- The runner uses `ENABLE_TOOL_SEARCH=auto:5` unless you set a value. The write phase reads the plan files for context.
- Set `CLAUDE_COMMANDS_FORCE_STREAM=1` to write stream logs (`claude-{kind}-*.log`). Set `CLAUDE_COMMANDS_DEBUG=1` to print the command arguments with the system prompt hidden.

See [Tests](../README.md#tests) for local verification.
