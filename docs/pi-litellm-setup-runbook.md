# Pi + LiteLLM setup

Self-service stages for `pi-commands` against a remote LiteLLM gateway. Claude Enterprise is unchanged. Isolation and pinned handoff: [root README](../README.md).

**Guided path:** `scripts/setup-pi-litellm.sh` (same eight stages, writes the files). Use this runbook to understand a stage or to do one by hand.

The only secret is `LITELLM_VIRTUAL_KEY` in gitignored `pi-commands/litellm.env`. `~/.pi/agent/models.json` (outside the repo) holds a `"!print-litellm-key.sh"` command reference, not the value. Checked-in: the two `*.example` files and `pi-commands/print-litellm-key.sh`.

## 1. Gateway access

Ask the LiteLLM administrator for:

- Gateway root URL → `LITELLM_BASE_URL` (example: `https://litellm.internal.example.com`)
- **Least-privilege** virtual key scoped to Pi → `LITELLM_VIRTUAL_KEY` (a key issued for Pi, not a personal Anthropic/OpenAI key and not a key issued for another tool)
- Exact Claude and GPT `model_name` aliases → `PI_MODEL_CLAUDE`, `PI_MODEL_GPT` (LiteLLM routes by alias; a mismatch is a gateway 404)
- Per alias, the context window and max output tokens the gateway actually allows. These go into `models.json` (stage 3); Pi uses them for compaction and request limits, so a guess that is too large fails late with a gateway 400.

**Done when:** you have the URL, the key, two aliases copied character-for-character, and two capability pairs from the administrator.

## 2. Node.js and Pi

```bash
node --version   # 22.19.0 or newer
npm install -g --ignore-scripts @earendil-works/pi-coding-agent
pi --version
```

`--ignore-scripts` disables dependency lifecycle scripts during install — Pi's own install docs note it does not need them for a normal npm install.

Note both versions somewhere you will find them if you later report a Node/Pi compatibility issue. They do not belong in `litellm.env`.

**Done when:** `node --version` is 22.19.0+ and `pi --version` prints.

## 3. Env file, models.json, skills

```bash
cp pi-commands/litellm.env.example pi-commands/litellm.env
chmod 600 pi-commands/litellm.env
```

The file holds the virtual key, so it is readable by you only. Fill `LITELLM_BASE_URL`, `LITELLM_VIRTUAL_KEY`, and the aliases. Merge the `litellm` provider from `pi-commands/models.json.example` into `~/.pi/agent/models.json` after a timestamped backup of any existing file.

- `baseUrl` = `${LITELLM_BASE_URL}/v1`
- each model `id` = the stage-1 alias
- `apiKey` is `"!'<absolute path>/pi-commands/print-litellm-key.sh'"` — quote the path: Pi runs the whole leading-`!` value as a shell command, so an unquoted checkout path containing a space breaks key resolution. Pi runs that script to resolve the key at request time (Pi `models.json` value resolution); the script reads `litellm.env` itself, so the key never needs to be in Pi's own process environment, and is not passively inherited by every subprocess `pi-plan`/`pi-write`'s `bash` tool spawns. `pi_runner.py` never passes `--api-key`, so the key is not visible in `ps` either. This does not sandbox Pi: a prompt-injected shell command can still read `litellm.env` or run the script directly, which is why stage 1 insists on a least-privilege key.
- `contextWindow` / `maxTokens` per model = the stage-1 capability pairs. The example file's numbers are placeholders, not gateway facts.

Skill discovery (shared `/skill-name` calls under Pi):

```json
{ "skills": ["~/.claude/skills"] }
```

in `~/.pi/agent/settings.json`. Pi reads skill paths from this file alone, so it is the one place to edit when a shared skill should appear or disappear under Pi.

**Done when:** `litellm.env` is filled, `models.json` has a `litellm` provider with matching ids and admin-confirmed capabilities, and skills point at `~/.claude/skills`.

## 4. Gateway readiness

Run these from the repo root. The subshell loads `litellm.env` for one command at a time and discards it; nothing is exported into your shell.

Discovery first — authenticated, not billable, and it proves URL, key, and alias spelling in one call. The header is read from stdin so the key never appears on argv:

```bash
( set -a; source pi-commands/litellm.env; set +a
  printf 'Authorization: Bearer %s\n' "$LITELLM_VIRTUAL_KEY" \
    | curl -fsS -H @- "$LITELLM_BASE_URL/v1/models" \
    | python3 -c 'import json,sys; print("\n".join(sorted(m["id"] for m in json.load(sys.stdin)["data"])))' )
```

A gateway `/health` that pings every model is also billable — use it as a one-off, not a cron.

**Done when:** `/v1/models` lists both aliases.

## 5. Pi readiness (billable)

```bash
pi --list-models litellm
```

The wizard confirms before this call (it contacts the gateway). Then one minimal request per alias confirms Pi itself can route through the gateway:

```bash
( set -a; source pi-commands/litellm.env; set +a
  unset LITELLM_VIRTUAL_KEY  # apiKey resolves via print-litellm-key.sh, not this env
  pi --provider litellm --model "$PI_MODEL_CLAUDE" -p "Say ok."
  pi --provider litellm --model "$PI_MODEL_GPT"    -p "Say ok." )
```

**Done when:** both aliases appear and are marked available in `--list-models`, and both return a short reply.

## 6. Source `pi-*`

Wrapper source lines: [root README](../README.md) Setup. Then:

```zsh
source ~/.zshrc
pi-plan --help
pi-write --help
pi-review --help
pi-handoff --help
pi-plan-status --help
```

**Done when:** every `pi-* --help` prints usage, `claude-plan --help` still prints usage, and `echo ${LITELLM_VIRTUAL_KEY-unset}` prints `unset` in that shell (the wrapper loads the file only inside the `pi-*` child).

## 7. Disposable workflow

Pi is **unsandboxed** in `pi-plan` and `pi-write`. Run this in a throwaway git repo. `pi-review` runs with `--tools read,grep,find,ls` (no `bash`), so a dirty tree after it means the restriction broke.

```bash
mkdir -p /tmp/pi-litellm-smoke && cd /tmp/pi-litellm-smoke && git init
pi-plan --ticket LOAN-99999 "Plan a trivial no-op change to README.md"
# approve in the plan session, or: touch "$AI_WORKFLOW_HOME/plans/LOAN-99999/.approved"
pi-handoff LOAN-99999
# wait until the pi-write session opened by handoff finishes
pi-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-99999/plan.md
git status
pi-plan-status LOAN-99999
```

**Done when:** `git status` is clean after `pi-review`, `pi-handoff` started `pi-write`, and `claude-handoff` still starts `claude-write`.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Gateway 404 / `model not found` | Alias in `litellm.env` differs from LiteLLM `model_name` | Re-copy the alias from the administrator (case-sensitive) |
| 401/403 | Key wrong/expired, or `authHeader` missing | `authHeader: true` in `models.json`; rotate the key with the administrator |
| `unknown provider litellm` or model unavailable in `/model` | `models.json` lacks the provider, or `apiKey` is not `"!<path>/print-litellm-key.sh"` (Pi treats a plain literal as the key itself) | Re-merge stage 3; keep the leading `!` and the absolute path |
| Wrong base path | `/v1` on the env URL xor missing from `models.json` | `baseUrl` is exactly `${LITELLM_BASE_URL}/v1` |
| Gateway 400 on long sessions | `contextWindow`/`maxTokens` above what the gateway allows | Set the stage-1 capability pairs in `models.json` |
| Stream/tool failures | Upstream lacks store or streamed tool input | `compat.supportsStore: false` (already in `models.json.example`) |
| Undo the merge | — | Restore the timestamped `models.json` backup from stage 3 |

## Rollback

1. Empty or delete `pi-commands/litellm.env` — `pi-*` exits on missing `LITELLM_*`.
2. Restore `~/.pi/agent/models.json` from backup.
3. Drop the `pi-commands.zsh` source line. Claude keeps working.

**Done when:** `pi-plan` exits on missing config and `claude-plan --help` still prints usage.
