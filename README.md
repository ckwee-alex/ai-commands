# AI commands

One repository for the Cursor and Claude Code workflow adapters plus the shared plan contract.

```
ai-commands/
  agent-commands/   Cursor adapter (agent-plan, agent-write, agent-review, …)
  claude-commands/  Claude Code adapter (claude-plan, claude-write, …)
  workflow/         Shared house rules and plan store
    house-rules/
    plans/<TICKET>/
```

Compatibility symlinks stay at the old Documents paths so `~/.zshrc`, `workspace_cleanup`, and existing `--plan` invocations keep working:

- `~/Documents/agent-commands` → `ai-commands/agent-commands`
- `~/Documents/claude-commands` → `ai-commands/claude-commands`
- `~/Documents/ai-workflow` → `ai-commands/workflow`

Ticket plans under `workflow/plans/` are local data and are gitignored.
