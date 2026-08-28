# AI commands

One repository for the Cursor and Claude Code workflow adapters plus the shared plan contract.

```
ai-commands/
  agent-commands/   Cursor adapter (agent-plan, agent-write, agent-review, …)
  claude-commands/  Claude Code adapter (claude-plan, claude-write, …)
  workflow/         Shared house rules, plan store, and stylesheet
    house-rules/
    plan_store.py
    report-style.css
    plans/<TICKET>/
```

All code and configuration use these canonical paths directly. There are no
compatibility symlinks or legacy path fallbacks.

Ticket plans under `workflow/plans/` are local data and are gitignored.
