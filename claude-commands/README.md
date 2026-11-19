# claude-commands

These commands use the Claude Enterprise login. An implementer subagent carries out each approved plan. See [setup and Codex review](../README.md) and [plan storage](../workflow/README.md).

## Commands

Run `claude-plan --help` to see the options. Put options before prompt text. If the prompt starts with a dash, use `--prompt=-text`.

| Command | Defaults |
|---------|----------|
| `claude-plan` | Opus 5.5, high effort, `auto` permission |
| `claude-write` | Uses Sonnet 5.5 with medium effort and `auto` permission. With `--plan`, starts an implementer subagent. |
| `claude-delegate TICKET` | Looks up the approved plan by ticket ID and starts the same subagent workflow. |
| `claude-plan-status` | Shows plan files, approval status, and logs. |

Use `--no-handoff` to plan and choose the next step yourself.

```zsh
claude-plan --no-handoff --ticket LOAN-12345 "Plan the requested change"
```

After approval, run `claude-delegate` from the repository recorded in `meta.json`.

```zsh
claude-delegate LOAN-12345
```

For automatic launch, omit `--no-handoff`. After approval and a successful planner exit, `claude-plan` starts the implementer in a new Orca terminal. Use one launch method per plan.

Automatic launch uses the same runner and workflow directory as planning. It passes the write and delegate settings from the planning shell. Claude Code uses the credentials available in the new terminal.

The implementer uses Sonnet 5.5 with medium effort and the Opus advisor by default.

Set `CLAUDE_DELEGATE_ADVISOR`, `CLAUDE_DELEGATE_MODEL`, or `CLAUDE_DELEGATE_EFFORT` to change the defaults.

## Session settings

- `CLAUDE_AUTOCOMPACT` defaults to `auto`. To set a fixed context limit, use a value from `100k` to `1m`.
- `CLAUDE_PERMISSION_MODE` defaults to `auto`. Claude checks deny rules before it applies the permission mode.
- The runner pins `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=0` for every Claude session.
- The runner uses `ENABLE_TOOL_SEARCH=auto:5` unless you set a value. The write phase reads the plan files for context.
- Set `CLAUDE_COMMANDS_FORCE_STREAM=1` to write stream logs (`claude-{kind}-*.log`). Set `CLAUDE_COMMANDS_DEBUG=1` to print the command arguments with the parent and subagent system prompts hidden.

See [Tests](../README.md#tests) for local verification.
