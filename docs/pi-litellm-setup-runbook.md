# Pi + LiteLLM setup

Self-service setup for `pi-commands` against a remote LiteLLM gateway, via the
`pi-provider-litellm` extension. Claude Enterprise is unchanged. Isolation and
pinned handoff: [root README](../README.md).

No secret lives in this repo: authentication is handled by `pi`'s own
`/login litellm`, stored in `~/.pi/agent/auth.json`. Checked in: only
`pi-commands/models.env.example`, a non-secret model/thinking selection file.

## 1. Install the extension

```bash
pi install npm:pi-provider-litellm
pi --version
```

Skip this step if `pi --help` already mentions LiteLLM discovery — the
extension is already installed.

**Done when:** `pi --help` shows LiteLLM discovery is active.

## 2. Authenticate

```bash
pi
/login litellm
```

Follow the interactive prompt (SSO/OAuth or a pasted key from your LiteLLM
administrator). This stores the credential in `~/.pi/agent/auth.json` — the
same trust model already used for Claude Enterprise login, and shared with any
other Pi usage on this machine.

Non-interactive alternative: set `LITELLM_BASE_URL` and `LITELLM_API_KEY` in
your shell instead of running `/login`. Stored credentials take precedence
when both are present.

**Done when:** `/login litellm` reports success (or the env vars are set).

## 3. Discover models and set env

```bash
pi --list-models litellm
cp pi-commands/models.env.example pi-commands/models.env
```

Copy the exact model ids `--list-models` reports into
`pi-commands/models.env`'s `PI_MODEL_CLAUDE`/`PI_MODEL_GPT` (and the
`PI_{PLAN,WRITE,REVIEW}_MODEL`/`_THINKING` selections that reference them).
Run `/litellm-refresh` inside `pi` if the gateway's catalog changes later.

Skill discovery (shared `/skill-name` calls under Pi) is unrelated to LiteLLM
but often set up alongside it:

```json
{ "skills": ["~/.claude/skills"] }
```

in `~/.pi/agent/settings.json`.

**Done when:** `models.env` has real model ids (not the placeholders) and
`pi --list-models litellm` marks them available.

## 4. Source `pi-*` and smoke test

Wrapper source lines: [root README](../README.md) Setup. Then:

```zsh
source ~/.zshrc
pi-plan --help
```

Run a disposable end-to-end check — Pi is **unsandboxed** in `pi-plan`/`pi-write`:

```bash
mkdir -p /tmp/pi-litellm-smoke && cd /tmp/pi-litellm-smoke && git init
pi-plan --ticket LOAN-99999 "Plan a trivial no-op change to README.md"
# approve in the plan session, or: touch "$AI_WORKFLOW_HOME/plans/LOAN-99999/.approved"
pi-handoff LOAN-99999
# wait until the pi-write session opened by handoff finishes
pi-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-99999/plan.md
git status
```

**Done when:** every `pi-* --help` prints usage, and `git status` is clean
after `pi-review` (its `--tools read,grep,find,ls` allowlist has no `bash`, so
a dirty tree means the restriction broke).

## Rollback

1. Run `/logout litellm` inside `pi` (or unset `LITELLM_BASE_URL`/`LITELLM_API_KEY`).
2. Empty or delete `pi-commands/models.env` — `pi-*` exits on missing `PI_*` config.
3. Drop the `pi-commands.zsh` source line. Claude keeps working.

**Done when:** `pi-plan` exits on missing config and `claude-plan --help` still prints usage.
