# pi-commands

Pi coding agent on a remote LiteLLM gateway, via the `pi-provider-litellm` extension. Plans and templates: [`workflow/README.md`](../workflow/README.md). Isolation, pinned handoff, wrapper source lines, rollback: [root README](../README.md). Gateway setup: [`docs/pi-litellm-setup-runbook.md`](../docs/pi-litellm-setup-runbook.md).

**Done when (setup):** `pi-plan --help` prints usage with no `models.env` present, and with `models.env` missing a value, `pi-plan --ticket LOAN-1 x` exits naming the variable before it writes anything under `plans/`.

## Commands

Flags: `pi-plan --help` (and the sibling `--help` texts — the wrapper hands `--help` to `pi_runner.py` before loading the model config, so the runner's argparse is the one copy of the usage text). Defaults: `models.env.example`.

| Command | Role |
|---------|------|
| `pi-plan` | Plan; model/thinking from `PI_PLAN_*` |
| `pi-write` | Implement; `PI_WRITE_*` |
| `pi-review` | Review; `PI_REVIEW_*`; `--tools read,grep,find,ls --no-extensions --no-approve` |
| `pi-handoff` | Pinned to `pi-write` for an approved plan |
| `pi-plan-status` | Local lifecycle |

```zsh
pi-plan --ticket LOAN-12345 "Plan the requested change"
pi-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
pi-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
pi-handoff LOAN-12345
```

## Unsandboxed

Pi is unsandboxed: `pi-plan` and `pi-write` run tools with this shell's filesystem and network. `pi-review` runs Pi with the read-only allowlist `--tools read,grep,find,ls` plus `--no-extensions --no-approve` — no `bash`, so no `git`/`gh` and no `/code-review`, and no extension code or project-local trust either (extensions run arbitrary code regardless of `--tools`); the shared review template tells Pi to review the working tree directly (its task context carries the review-evidence note). Acceptance for review prompt or tool-restriction changes: a **disposable** repository, then `git status` clean.

## Env gotchas

`models.env.example` is the variable list — model/thinking selection only, nothing secret. These are the mismatches the file cannot see:

- Authentication is not this file's job. Run `/login litellm` once inside `pi` (interactive SSO/OAuth or a pasted key), stored in `~/.pi/agent/auth.json` — the same trust model claude-commands already uses for Claude Enterprise login. `LITELLM_BASE_URL`/`LITELLM_API_KEY` env vars work too, as a non-interactive alternative; stored credentials take precedence when both are present.
- Model ids are discovered automatically by the `pi-provider-litellm` extension (`/model/info` → `/v1/models` fallback), not hand-catalogued. Run `pi --list-models litellm` to see exactly what the gateway reports, and copy those ids verbatim into `PI_{PLAN,WRITE,REVIEW}_MODEL`. `/litellm-refresh` inside `pi` re-runs discovery if the gateway's catalog changes.
- `--provider litellm` is a constant. A `PI_PROVIDER` variable is ignored.
- Shared `/skill-name` calls resolve through `~/.pi/agent/settings.json` `"skills": ["~/.claude/skills"]` (runbook step). That file is the one place skill paths live; a skill missing under Pi is a `settings.json` fix.
- Interactive on a TTY; stream (`--print --mode json`) when non-TTY or `PI_COMMANDS_FORCE_STREAM=1`. Logs: `pi-{plan,write,review}-*.log`.
- `PI_COMMANDS_DEBUG=1` prints argv on stderr with the system prompt redacted. No secret is on argv to redact.

Tests: [root README](../README.md) Tests. Live gateway calls stay in the runbook.
