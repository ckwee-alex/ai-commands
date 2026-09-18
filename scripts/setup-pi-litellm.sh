#!/usr/bin/env bash
#
# Guided setup for pi-commands against a remote LiteLLM gateway. The same eight
# stages, written for doing by hand: docs/pi-litellm-setup-runbook.md.
#
# Layout: everything above the "STAGES" marker is the helper library the stages
# call (prompting, env-file upserts, progress frames). The stages themselves
# follow the marker, one stage() per runbook section.

set -euo pipefail

# ──────────────────────────────────────────────────────────────────────────
# Helper library — each function is used by the stages below, directly or via
# another helper (the `_`-prefixed ones are internal to this block).
# ──────────────────────────────────────────────────────────────────────────

if [[ -t 1 ]] && command -v tput >/dev/null 2>&1 && [[ "$(tput colors 2>/dev/null || echo 0)" -ge 8 ]]; then
  BOLD=$(tput bold); DIM=$(tput dim); RESET=$(tput sgr0)
  BLUE=$(tput setaf 4); GREEN=$(tput setaf 2); YELLOW=$(tput setaf 3); RED=$(tput setaf 1)
else
  BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""; RED=""
fi

# Author sets this at the top of the stages section.
TOTAL_STAGES=0

_STAGE_INDEX=0
ENV_FILE="${ENV_FILE:-.env}"
WRITTEN_ENV=()    # KEYs written to ENV_FILE this run
SKIPPED=()        # things we couldn't do (e.g. pi not installed)

# _clear — wipe the terminal so only the current step is on screen. No-op when
# output isn't a terminal, so piped logs stay readable.
_clear() {
  [[ -t 1 ]] || return 0
  if command -v tput >/dev/null 2>&1; then tput clear; else printf '\033[2J\033[3J\033[H'; fi
}

# banner "Title" — opening frame: what this wizard does.
banner() {
  _clear
  printf '\n%s%s  %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"
  printf '%s  %s stages%s\n\n' "$DIM" "$TOTAL_STAGES" "$RESET"
  printf '%s  Have the gateway URL, virtual key, and model aliases from your LiteLLM\n' "$DIM"
  printf '  administrator ready. Stop any time with Ctrl-C and re-run later — the\n'
  printf '  wizard offers values already saved in litellm.env as defaults.%s\n' "$RESET"
  pause "Ready to start?"
}

# stage "Name" — clear the screen, then announce a stage and show progress.
# Clearing keeps only the current step on screen.
stage() {
  _clear
  _STAGE_INDEX=$((_STAGE_INDEX + 1))
  printf '\n%s%s▸ Stage %s/%s · %s%s\n' \
    "$BOLD" "$BLUE" "$_STAGE_INDEX" "$TOTAL_STAGES" "$1" "$RESET"
}

# say "..." — a plain instruction line.
say()  { printf '  %s\n' "$1"; }
# note "..." — a dimmed aside; warn "..." — a highlighted caution.
note() { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }
warn() { printf '  %s⚠ %s%s\n' "$YELLOW" "$1" "$RESET"; }

# pause "msg" — wait for the human to press Enter.
pause() {
  printf '  %s%s%s ' "$DIM" "${1:-Press Enter to continue}" "$RESET"
  read -r _ || true
}

# confirm "question" — y/N gate; returns success on yes.
confirm() {
  local reply=""
  printf '  %s? %s [y/N] ' "$YELLOW" "$1"
  read -r reply || true
  [[ "$reply" =~ ^[Yy] ]]
}

# _existing KEY — current value of KEY in ENV_FILE, if any. Sources the file in
# a subshell so the value comes back decoded: write_env stores values %q-quoted
# and write_env_ref stores $REF lines, and both must round-trip unchanged when a
# re-run keeps the current value. Sourcing is the same trust the pi-* wrapper
# extends to this file. Nothing sourced reaches the wizard's own shell.
_existing() {
  [[ -f "$ENV_FILE" ]] || return 1
  local value
  value=$(
    set +eu
    # shellcheck disable=SC1090
    source "$ENV_FILE" >/dev/null 2>&1
    printf '%s' "${!1-}"
  ) || return 1
  [[ -n "$value" ]] || return 1
  printf '%s' "$value"
}

# _ask KEY "Prompt" [secret] — read a value into $KEY. Offers the existing .env
# value as a default on re-runs (Enter keeps it). With a third argument the input
# is hidden. `ask` and `ask_secret` are the two public spellings.
_ask() {
  local key="$1" prompt="$2" secret="${3:-}" current input
  current=$(_existing "$key" || true)
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[Enter keeps current]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  if [[ -n "$secret" ]]; then
    if ! read -rs input; then
      printf '\n'
      printf '  %s✗ input closed (EOF) — re-run interactively to answer this prompt.%s\n' "$RED" "$RESET" >&2
      exit 1
    fi
    printf '\n'
  else
    if ! read -r input; then
      printf '  %s✗ input closed (EOF) — re-run interactively to answer this prompt.%s\n' "$RED" "$RESET" >&2
      exit 1
    fi
  fi
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}
ask()        { _ask "$1" "$2"; }
ask_secret() { _ask "$1" "$2" secret; }

# ask_required VAR "Prompt" [secret] — like ask/ask_secret, but re-prompts on a
# blank answer instead of writing an empty value.
ask_required() {
  local key="$1" prompt="$2" secret="${3:-}"
  while true; do
    _ask "$key" "$prompt" "$secret"
    [[ -n "${!key}" ]] && return 0
    warn "a value is required"
  done
}

# ask_number VAR "Prompt" DEFAULT — ask, fall back to DEFAULT on empty or
# non-numeric input. Values are not persisted to ENV_FILE: they belong to
# models.json, which stage 3 writes.
ask_number() {
  local key="$1" prompt="$2" default="$3"
  ask "$key" "$prompt [$default]:"
  if [[ ! "${!key}" =~ ^[0-9]+$ ]]; then
    [[ -n "${!key}" ]] && warn "not a number — using $default"
    printf -v "$key" '%s' "$default"
  fi
}

# existing_model_limit MODEL_ID FIELD DEFAULT — the contextWindow/maxTokens
# already configured for MODEL_ID in $MODELS_JSON's litellm provider, or
# DEFAULT when there is no matching entry (new alias, missing file, first
# run). Callers pass this as ask_number's DEFAULT so a rerun's Enter keeps an
# administrator-confirmed limit instead of quietly resetting it to a
# placeholder — models.json itself is never read by ask_number.
existing_model_limit() {
  local model_id="$1" field="$2" default="$3"
  if [[ -f "$MODELS_JSON" ]]; then
    python3 - "$MODELS_JSON" "$model_id" "$field" "$default" <<'PYEOF'
import json
import sys

path, model_id, field, default = sys.argv[1:5]
try:
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    for model in config.get("providers", {}).get("litellm", {}).get("models", []):
        if model.get("id") == model_id and field in model:
            print(model[field])
            sys.exit(0)
except (OSError, json.JSONDecodeError):
    pass
print(default)
PYEOF
  else
    printf '%s\n' "$default"
  fi
}

# _upsert_env KEY RHS — replace or append the `KEY=RHS` line in ENV_FILE (creating
# the file). RHS is written verbatim; the two public writers below decide how it
# is quoted. Idempotent.
_upsert_env() {
  local key="$1" rhs="$2" tmp
  touch "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  tmp=$(mktemp)
  grep -vE "^${key}=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$key" "$rhs" >> "$tmp"
  mv "$tmp" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  WRITTEN_ENV+=("$key")
  printf '  %s✓ wrote%s %s → %s\n' "$GREEN" "$RESET" "$key" "$ENV_FILE"
}

# write_env KEY VALUE — VALUE is %q-quoted so sourcing litellm.env cannot execute
# metacharacters from user input.
write_env() {
  local quoted
  printf -v quoted '%q' "$2"
  _upsert_env "$1" "$quoted"
}

# write_env_ref KEY OTHER_KEY — write KEY=$OTHER_KEY (phase models reuse aliases).
write_env_ref() {
  if [[ ! "$2" =~ ^[A-Z][A-Z0-9_]*$ ]]; then
    warn "skipped unsafe env reference $1 -> $2"
    return 1
  fi
  _upsert_env "$1" "\$$2"
}

# finish — clear, then a closing summary of everything configured.
finish() {
  _clear
  printf '\n%s%s  ✓ Setup complete%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} )) && note "wrote ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE: ${WRITTEN_ENV[*]}"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to do by hand:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}

# ──────────────────────────────────────────────────────────────────────────
# STAGES — one stage() per runbook section, in the runbook's order.
# TOTAL_STAGES must equal the number of stage() calls.
# ──────────────────────────────────────────────────────────────────────────

TOTAL_STAGES=8

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${REPO_ROOT}/pi-commands/litellm.env"
MODELS_JSON="${HOME}/.pi/agent/models.json"
SETTINGS_JSON="${HOME}/.pi/agent/settings.json"

banner "Pi + LiteLLM setup"

# ── Stage 1: gateway access from the administrator ─────────────────────────
stage "LiteLLM gateway access"
say "Get these from whoever administers your LiteLLM gateway — you cannot"
say "self-serve a virtual key or model aliases."
ask_required LITELLM_BASE_URL "Gateway root URL (e.g. https://litellm.internal.example.com):"
ask_required LITELLM_VIRTUAL_KEY "Least-privilege LiteLLM virtual key for Pi:" secret
# _ask reassigns via printf -v, which does not clear an export attribute this
# variable already had if the wizard was launched from a shell that exported
# it. Drop that attribute now (value is unchanged) so it is not inherited by
# every subprocess this script runs from here on (node/npm, the config-merge
# python3 process, discovery) — not just the stage-5 pi calls.
declare +x LITELLM_VIRTUAL_KEY
say "Model aliases must match the gateway's LiteLLM model_name EXACTLY (case-sensitive)."
ask_required PI_MODEL_CLAUDE "Claude model_name alias on the gateway:"
ask_required PI_MODEL_GPT "GPT model_name alias on the gateway:"
say "Per-alias limits the gateway actually allows. Ask the administrator; the"
say "defaults are placeholders, and a too-large value fails late with a 400."
ask_number CLAUDE_CONTEXT_WINDOW "Claude alias context window (tokens)" \
  "$(existing_model_limit "$PI_MODEL_CLAUDE" contextWindow 200000)"
ask_number CLAUDE_MAX_TOKENS "Claude alias max output tokens" \
  "$(existing_model_limit "$PI_MODEL_CLAUDE" maxTokens 64000)"
ask_number GPT_CONTEXT_WINDOW "GPT alias context window (tokens)" \
  "$(existing_model_limit "$PI_MODEL_GPT" contextWindow 272000)"
ask_number GPT_MAX_TOKENS "GPT alias max output tokens" \
  "$(existing_model_limit "$PI_MODEL_GPT" maxTokens 64000)"
write_env LITELLM_BASE_URL "$LITELLM_BASE_URL"
write_env LITELLM_VIRTUAL_KEY "$LITELLM_VIRTUAL_KEY"
write_env PI_MODEL_CLAUDE "$PI_MODEL_CLAUDE"
write_env PI_MODEL_GPT "$PI_MODEL_GPT"
write_env_ref PI_PLAN_MODEL PI_MODEL_CLAUDE
write_env PI_PLAN_THINKING "high"
write_env_ref PI_WRITE_MODEL PI_MODEL_CLAUDE
write_env PI_WRITE_THINKING "medium"
write_env_ref PI_REVIEW_MODEL PI_MODEL_GPT
write_env PI_REVIEW_THINKING "high"

# ── Stage 2: Node.js and Pi ─────────────────────────────────────────────────
stage "Node.js and Pi versions"
node_ready=false
if command -v node >/dev/null 2>&1; then
  say "node $(node --version) found."
  if node -e 'const [maj,min,patch]=process.version.slice(1).split(".").map(Number); process.exit((maj>22||(maj===22&&min>=19))?0:1)'; then
    say "OK — meets the 22.19.0+ requirement."
    node_ready=true
  else
    warn "Node is older than 22.19.0 — upgrade before continuing."
  fi
else
  warn "node not found on PATH. Install Node.js 22.19.0+ before continuing."
fi
if command -v pi >/dev/null 2>&1; then
  say "pi $(pi --version 2>/dev/null || echo '(version unknown)') found."
elif [[ "$node_ready" == true ]] && command -v npm >/dev/null 2>&1; then
  warn "pi not found on PATH."
  if confirm "Install @earendil-works/pi-coding-agent globally now (npm install -g --ignore-scripts)?"; then
    npm install -g --ignore-scripts @earendil-works/pi-coding-agent
  else
    SKIPPED+=("install Pi: npm install -g --ignore-scripts @earendil-works/pi-coding-agent")
  fi
else
  # Offering the install here would either abort the whole script under
  # `set -e` (npm missing along with node) or install a Pi build that cannot
  # run under too-old a Node — neither belongs behind "yes" to a confirm.
  warn "pi not found on PATH, and Node.js 22.19.0+ with npm is not available — cannot install it now."
  SKIPPED+=("install Node.js 22.19.0+, then: npm install -g --ignore-scripts @earendil-works/pi-coding-agent")
fi
if command -v pi >/dev/null 2>&1; then
  say "pi $(pi --version 2>/dev/null || echo '(version unknown)') ready."
fi
note "Versions are shown here, not written to litellm.env — that file holds gateway settings only."

# ── Stage 3: merge Pi's model config ────────────────────────────────────────
stage "Merge the LiteLLM provider into Pi's model catalog"
say "Target file: $MODELS_JSON"
mkdir -p "$(dirname "$MODELS_JSON")"
if [[ -f "$MODELS_JSON" ]]; then
  backup="${MODELS_JSON}.bak.$(date +%Y%m%d%H%M%S)"
  cp "$MODELS_JSON" "$backup"
  say "backed up existing models.json to $backup"
else
  printf '{}' > "$MODELS_JSON"
fi
# Only non-secret values cross into the merge script; apiKey is written as a
# "!command" that runs print-litellm-key.sh to resolve the key at request time.
# Pi never sees LITELLM_VIRTUAL_KEY in its own process environment this way, so
# it is no longer passively inherited by every subprocess Pi's `bash` tool
# spawns (see pi_runner.py pi_environment() and pi-commands/README.md). That
# tool is still an unsandboxed shell, so it can deliberately read the key —
# the least-privilege virtual key from stage 1 is what bounds that risk.
PI_MODEL_CLAUDE="$PI_MODEL_CLAUDE" PI_MODEL_GPT="$PI_MODEL_GPT" LITELLM_BASE_URL="$LITELLM_BASE_URL" \
CLAUDE_CONTEXT_WINDOW="$CLAUDE_CONTEXT_WINDOW" CLAUDE_MAX_TOKENS="$CLAUDE_MAX_TOKENS" \
GPT_CONTEXT_WINDOW="$GPT_CONTEXT_WINDOW" GPT_MAX_TOKENS="$GPT_MAX_TOKENS" \
PRINT_KEY_SCRIPT="${REPO_ROOT}/pi-commands/print-litellm-key.sh" \
  python3 - "$MODELS_JSON" <<'PYEOF'
import json
import os
import shlex
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    config = json.load(f) if os.path.getsize(path) else {}

config.setdefault("providers", {})
config["providers"]["litellm"] = {
    "baseUrl": f"{os.environ['LITELLM_BASE_URL']}/v1",
    "api": "openai-completions",
    # Pi runs the "!..." value through a shell, so the path must be quoted —
    # an unquoted checkout path with a space breaks key resolution.
    "apiKey": f"!{shlex.quote(os.environ['PRINT_KEY_SCRIPT'])}",
    "authHeader": True,
    "compat": {"supportsStore": False},
    "models": [
        {
            "id": os.environ["PI_MODEL_CLAUDE"],
            "name": "Claude (via LiteLLM)",
            "reasoning": True,
            "input": ["text", "image"],
            "contextWindow": int(os.environ["CLAUDE_CONTEXT_WINDOW"]),
            "maxTokens": int(os.environ["CLAUDE_MAX_TOKENS"]),
        },
        {
            "id": os.environ["PI_MODEL_GPT"],
            "name": "GPT (via LiteLLM)",
            "reasoning": True,
            "input": ["text", "image"],
            "contextWindow": int(os.environ["GPT_CONTEXT_WINDOW"]),
            "maxTokens": int(os.environ["GPT_MAX_TOKENS"]),
        },
    ],
}

with open(path, "w", encoding="utf-8") as f:
    json.dump(config, f, indent=2)
    f.write("\n")
PYEOF
say "merged. Other providers already in models.json were left untouched."

say "Configuring skill discovery in $SETTINGS_JSON (Claude-compatible skills)..."
# Merged in place without a backup: the merge appends one path to the "skills"
# array and touches no other key, so a re-run or an undo is a one-line edit.
mkdir -p "$(dirname "$SETTINGS_JSON")"
[[ -f "$SETTINGS_JSON" ]] || printf '{}' > "$SETTINGS_JSON"
python3 - "$SETTINGS_JSON" <<'PYEOF'
import json
import os
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    settings = json.load(f) if os.path.getsize(path) else {}

skills = settings.get("skills") or []
claude_skills = str(os.path.expanduser("~/.claude/skills"))
if claude_skills not in skills:
    skills.append(claude_skills)
settings["skills"] = skills

with open(path, "w", encoding="utf-8") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")
PYEOF
say "done."

# ── Stage 4: gateway readiness (confirm first) ─────────────────────────────
stage "Verify gateway discovery and readiness"
say "Discovery: an authenticated GET $LITELLM_BASE_URL/v1/models. Not billable;"
say "proves URL, key, and alias spelling in one call. The key is sent as a header"
say "read from stdin, so it never appears on a process argv."
if confirm "Query /v1/models now?"; then
  # Header via stdin (-H @-) keeps the key out of `ps`. Only model ids are printed.
  if listing=$(printf 'Authorization: Bearer %s\n' "$LITELLM_VIRTUAL_KEY" \
      | curl -fsS -H @- "${LITELLM_BASE_URL}/v1/models" \
      | python3 -c 'import json,sys; print("\n".join(sorted(m["id"] for m in json.load(sys.stdin)["data"])))'); then
    for alias in "$PI_MODEL_CLAUDE" "$PI_MODEL_GPT"; do
      if grep -qxF -- "$alias" <<<"$listing"; then
        say "✓ $alias is listed by the gateway."
      else
        warn "$alias is NOT in the gateway's model list — re-check the alias with the administrator."
      fi
    done
  else
    warn "discovery failed — see docs/pi-litellm-setup-runbook.md#8-troubleshooting (401/403: key or authHeader; 404: base URL)"
  fi
else
  SKIPPED+=("discovery: curl -H 'Authorization: Bearer …' \$LITELLM_BASE_URL/v1/models")
fi

# ── Stage 5: Pi readiness (confirm first, billable) ────────────────────────
stage "Confirm Pi sees both aliases and can route through the gateway"
# _ask (stage 1) reassigns this via printf -v, which does not clear an export
# attribute the variable already had if this wizard was launched from a shell
# that had it exported. Unset it explicitly so every `pi` call below is
# guaranteed not to have it, regardless of how this shell started.
unset LITELLM_VIRTUAL_KEY
if confirm "Run 'pi --list-models litellm' now? This contacts the gateway."; then
  pi --list-models litellm || warn "pi --list-models litellm failed — re-check models.json"
else
  SKIPPED+=("pi --list-models litellm")
fi

warn "This sends a real, billable request to each model alias."
if confirm "Send one minimal prompt to each of $PI_MODEL_CLAUDE and $PI_MODEL_GPT now?"; then
  # No --api-key on argv and no LITELLM_VIRTUAL_KEY in this call's environment;
  # pi resolves the key by running models.json's "!print-litellm-key.sh" command.
  pi --provider litellm --model "$PI_MODEL_CLAUDE" -p "Say ok." \
    && say "$PI_MODEL_CLAUDE responded." || warn "$PI_MODEL_CLAUDE failed — see docs/pi-litellm-setup-runbook.md#8-troubleshooting"
  pi --provider litellm --model "$PI_MODEL_GPT" -p "Say ok." \
    && say "$PI_MODEL_GPT responded." || warn "$PI_MODEL_GPT failed — see docs/pi-litellm-setup-runbook.md#8-troubleshooting"
else
  SKIPPED+=("smoke-test both model aliases: pi --provider litellm --model <alias> -p 'Say ok.'")
fi

# ── Stage 6: source the shell functions ─────────────────────────────────────
stage "Source pi-commands (Claude wrapper stays separate)"
say "Paste the two source lines from the repo README Setup section into ~/.zshrc"
say "(replaces any agent-commands.zsh source)."
pause "Add those lines, then press Enter to continue."
if confirm "Run 'source ~/.zshrc' and test pi-plan --help now?"; then
  zsh -ic 'source ~/.zshrc && pi-plan --help' || warn "pi-plan --help failed — check the source lines above"
  # The wrapper must load litellm.env only inside the pi-* child, never into the shell.
  if [[ "$(zsh -ic 'source ~/.zshrc; print -r -- "${LITELLM_VIRTUAL_KEY-unset}"' 2>/dev/null | tail -n1)" == "unset" ]]; then
    say "✓ the interactive shell does not hold LITELLM_VIRTUAL_KEY."
  else
    warn "LITELLM_VIRTUAL_KEY is exported in your interactive shell — something other than pi-commands.zsh is sourcing litellm.env."
  fi
else
  SKIPPED+=("source ~/.zshrc and confirm pi-plan/pi-write/pi-review/pi-handoff/pi-plan-status --help")
fi

# ── Stage 7: exercise the full workflow (guidance only — not automated) ────
stage "Exercise the workflow in a disposable repository"
warn "This wizard will NOT run this stage for you — pi-plan and pi-write are not"
warn "sandboxed, and this step should never run against a repository you care about."
say "In a throwaway git repo:"
say "  pi-plan --ticket LOAN-99999 'Plan a trivial no-op change to README.md'"
say "  pi-handoff LOAN-99999"
say "  wait until the pi-write terminal opened by handoff finishes"
say "  pi-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-99999/plan.md"
say "  git status   # must be clean: pi-review runs with --tools read,grep,find,ls"
pause "Press Enter once you've done this manually (or plan to do it later)."

# ── Stage 8: recap ──────────────────────────────────────────────────────────
stage "Recap"
say "litellm.env: $ENV_FILE"
say "models.json: $MODELS_JSON"
say "settings.json: $SETTINGS_JSON"
say "Full detail and rollback steps: docs/pi-litellm-setup-runbook.md"
# ──────────────────────────────────────────────────────────────────────────

finish
