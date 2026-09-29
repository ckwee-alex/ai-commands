# pi-commands

Pi coding agent on a remote LiteLLM gateway. Plans and templates: [`workflow/README.md`](../workflow/README.md). Isolation, pinned handoff, wrapper source lines, rollback: [root README](../README.md). Gateway stages: [`docs/pi-litellm-setup-runbook.md`](../docs/pi-litellm-setup-runbook.md) or `scripts/setup-pi-litellm.sh`.

**Done when (setup):** `pi-plan --help` prints usage with no `litellm.env` present, and with `litellm.env` missing a value, `pi-plan --ticket LOAN-1 x` exits naming the variable before it writes anything under `plans/`.

## Commands

Flags: `pi-plan --help` (and the sibling `--help` texts — the wrapper hands `--help` to `pi_runner.py` before loading the gateway config, so the runner's argparse is the one copy of the usage text). Defaults: `litellm.env.example`.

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

Pi is unsandboxed: `pi-plan` and `pi-write` run tools with this shell's filesystem and network. `pi-review` runs Pi with the read-only allowlist `--tools read,grep,find,ls` plus `--no-extensions --no-approve` — no `bash`, so no `git`/`gh` and no `/code-review`, and no extension code or project-local trust either (extensions run arbitrary code regardless of `--tools`); the shared review template tells Pi to review the working tree directly (`{{reviewEvidence}}`). Acceptance for review prompt or tool-restriction changes: a **disposable** repository, then `git status` clean.

## Env gotchas

`litellm.env.example` is the variable list. These are the mismatches the file cannot see:

- `LITELLM_BASE_URL` is the gateway **root**; `~/.pi/agent/models.json` `baseUrl` is `${LITELLM_BASE_URL}/v1`.
- The virtual key is never placed on argv, and it never reaches the Pi child's own process environment either: `pi_environment()` strips `LITELLM_VIRTUAL_KEY` before spawning `pi`. Instead, `models.json` `"apiKey": "!print-litellm-key.sh"` runs that script, which reads `litellm.env` itself and prints the key. This stops the key from being *passively* inherited by every subprocess Pi's `bash` tool spawns during `pi-plan`/`pi-write` — it is not a sandbox. A prompt-injected command still has a real shell as the same OS user, so it can deliberately `cat litellm.env` or run `print-litellm-key.sh` itself and get the same value. `pi-review`'s `read`/`grep`/`find`/`ls` tools are exposed to the same risk even without `bash`: Pi's built-in `read` tool takes an absolute path and runs with the pi process's own file permissions (no path sandbox), so it can read `litellm.env` too and the model could surface its contents in a review comment. The mitigation for all of this is the **least-privilege virtual key** from stage 1 (`docs/pi-litellm-setup-runbook.md`), not `--tools` or this script — an external broker or a real sandbox would be needed to fully close the gap, and neither is in scope here. A `models.json` without the `litellm` provider entry fails with an unknown-provider error, not an auth error.
- `--provider litellm` is a constant. A `PI_PROVIDER` variable is ignored.
- Shared `/skill-name` calls resolve through `~/.pi/agent/settings.json` `"skills": ["~/.claude/skills"]` (runbook stage 3 / wizard stage 3). That file is the one place skill paths live; a skill missing under Pi is a `settings.json` fix.
- Interactive on a TTY; stream (`--print --mode json`) when non-TTY or `PI_COMMANDS_FORCE_STREAM=1`. Logs: `pi-{plan,write,review}-*.log`.
- `PI_COMMANDS_DEBUG=1` prints argv on stderr with the system prompt redacted. No secret is on argv to redact.

Tests: [root README](../README.md) Tests. Live gateway calls stay in the runbook.
