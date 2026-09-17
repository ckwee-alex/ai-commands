# AI commands

Two isolated adapters over one plan contract.

| Path | Reach when |
|------|------------|
| [`workflow/README.md`](workflow/README.md) | Editing templates, plan.md / plan.html, or the plan store |
| [`claude-commands/README.md`](claude-commands/README.md) | Running `claude-*` on Claude Enterprise |
| [`pi-commands/README.md`](pi-commands/README.md) | Running `pi-*` on LiteLLM |
| [`docs/pi-litellm-setup-runbook.md`](docs/pi-litellm-setup-runbook.md) | Configuring the gateway by hand |
| [`scripts/setup-pi-litellm.sh`](scripts/setup-pi-litellm.sh) | Walking those same stages interactively |

Canonical layout: `claude-commands/`, `pi-commands/`, `workflow/` (templates, `plan_store.py`, `runner_common.py`, `report-style.css`, gitignored `plans/<TICKET>/`). Paths are used as written.

## Isolation

This section is the single home for the credential boundary; the adapter READMEs and runbook point here.

- `claude-commands.zsh` reads no config file. `claude-*` runs on the Claude Enterprise login.
- `pi-commands.zsh` sources `pi-commands/litellm.env` **inside the `pi-*` dispatch subshell only**. The interactive shell never holds `LITELLM_*`/`PI_*` — the wrapper keeps its own home in a private variable and exports `PI_COMMANDS_HOME` only into that subshell — so nothing else you start from it inherits the virtual key. `--help` is handed to the runner before the file is read.
- Each **child** also drops the other's variables: Claude drops `LITELLM_*`/`PI_*`, Pi drops `CLAUDE_*`/`ANTHROPIC_*` (Pi reaches Anthropic only through the gateway, so a personal key has no use there).
- The virtual key never appears on a process argv, and is never passively inherited from Pi's own process environment either: `~/.pi/agent/models.json` resolves it via `"apiKey": "!print-litellm-key.sh"`, a command Pi runs itself that reads `litellm.env` directly. This is not a sandbox: `pi-plan`/`pi-write` give the model a real shell, which can still deliberately read the key file — see `pi-commands/README.md` Env gotchas.
- **Pinned handoff:** `claude-handoff` starts `claude-write`; `pi-handoff` starts `pi-write`. There is no runner selector.

## Setup

```zsh
[[ -f "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh" ]] && source "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh"
[[ -f "$HOME/Documents/ai-commands/pi-commands/pi-commands.zsh" ]] && source "$HOME/Documents/ai-commands/pi-commands/pi-commands.zsh"
```

This is the source line for both wrappers (replaces any `agent-commands.zsh` source). Claude is ready after reload. Pi needs the wizard or the runbook.

**Done when:** `claude-plan --help` and `pi-plan --help` both print usage; neither needs `litellm.env`.

## Rollback

Pi only: [runbook § Rollback](docs/pi-litellm-setup-runbook.md#rollback) — empty `litellm.env`, restore the `models.json` backup, drop the `pi-commands.zsh` source line. Claude has nothing to roll back; remove its source line to stop using it.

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
