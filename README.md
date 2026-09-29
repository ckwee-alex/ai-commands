# AI commands

Two isolated adapters over one plan contract.

| Path | Reach when |
|------|------------|
| [`workflow/README.md`](workflow/README.md) | Editing templates, plan.md / plan.html, or the plan store |
| [`claude-commands/README.md`](claude-commands/README.md) | Running `claude-*` on Claude Enterprise |
| [`pi-commands/README.md`](pi-commands/README.md) | Running `pi-*` on LiteLLM |
| [`docs/pi-litellm-setup-runbook.md`](docs/pi-litellm-setup-runbook.md) | Configuring the gateway |

Canonical layout: `claude-commands/`, `pi-commands/`, `workflow/` (templates, `plan_store.py`, `runner_common.py`, `report-style.css`, gitignored `plans/<TICKET>/`). Paths are used as written.

## Isolation

This section is the single home for the credential boundary; the adapter READMEs and runbook point here.

- `claude-commands.zsh` reads no config file. `claude-*` runs on the Claude Enterprise login.
- `pi-commands.zsh` sources `pi-commands/models.env` **inside the `pi-*` dispatch subshell only**. The interactive shell never holds `PI_*` — the wrapper keeps its own home in a private variable and exports `PI_COMMANDS_HOME` only into that subshell. `--help` is handed to the runner before the file is read.
- Each **child** also drops the other's variables: Claude drops `LITELLM_*`/`PI_*`, Pi drops `CLAUDE_*`/`ANTHROPIC_*` (Pi reaches Anthropic only through the gateway, so a personal key has no use there).
- LiteLLM authentication is not a repo-managed secret: `pi`'s own native `/login litellm` stores the credential in `~/.pi/agent/auth.json` — the same trust model already used for Claude Enterprise login. `models.env` only carries non-secret model/thinking selection, and `pi_runner.py` never places anything secret on argv or in the child environment — see `pi-commands/README.md` Env gotchas.
- **Pinned handoff:** `claude-handoff` starts `claude-write`; `pi-handoff` starts `pi-write`. There is no runner selector.

## Setup

```zsh
[[ -f "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh" ]] && source "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh"
[[ -f "$HOME/Documents/ai-commands/pi-commands/pi-commands.zsh" ]] && source "$HOME/Documents/ai-commands/pi-commands/pi-commands.zsh"
```

This is the source line for both wrappers (replaces any `agent-commands.zsh` source). Claude is ready after reload. Pi needs the runbook (`/login litellm` plus `pi-commands/models.env`).

**Done when:** `claude-plan --help` and `pi-plan --help` both print usage; neither needs `models.env` to print help.

## Rollback

Pi only: [runbook § Rollback](docs/pi-litellm-setup-runbook.md#rollback) — `/logout litellm`, empty `models.env`, drop the `pi-commands.zsh` source line. Claude has nothing to roll back; remove its source line to stop using it.

## Tests

Offline — no Claude, Pi, or LiteLLM network calls.

```zsh
python3 test_shared_contract.py
python3 claude-commands/test_claude_runner.py
python3 pi-commands/test_pi_runner.py
python3 workflow/test_plan_store.py
python3 workflow/test_prompt_render.py
python3 workflow/test_runner_common.py
python3 workflow/test_automation_prompts.py
python3 workflow/test_render_digest.py
```

**Done when:** every command exits 0.
