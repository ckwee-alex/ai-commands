# agent-plan / agent-write / agent-review / agent-handoff — Orca cursor-agent routing
# Source from ~/.zshrc:
#   [[ -f "$HOME/Documents/agent-commands/agent-commands.zsh" ]] && source "$HOME/Documents/agent-commands/agent-commands.zsh"
#
# Feedback bridge: automations (Confluence digest, session-cleanup) call
# ~/Documents/orca-feedback-bridge/feedback_bridge.py directly. agent-commands
# delegates via orca_adapter.py — see AUTOMATIONS.md.

: "${AGENT_COMMANDS_HOME:=$HOME/Documents/agent-commands}"
: "${ORCA_FEEDBACK_BRIDGE:=$HOME/Documents/orca-feedback-bridge/feedback_bridge.py}"
AGENT_COMMANDS_VERSION=2026-08-12.6
# documents (default) = ~/Documents/agent-commands/plans/<TICKET>/  — survives worktree deletion
# repo                  = docs/plans/<TICKET>/ under the current repo worktree
: "${AGENT_PLAN_STORE:=documents}"

_agent_cmds_hint() {
    [[ -n "$AGENT_PLAN_QUIET" ]] && return 0
    print -u2 -- "$1"
}

_agent_cmds_usage() {
    local cmd="$1"
    case "$cmd" in
        agent-plan)
            cat <<'EOF'
Usage: agent-plan [options] [--ticket TICKET] [prompt...]

Architectural planning (cursor-agent --plan). Writes plan.md + plan.html, opens HTML
review in Orca, and stays available for browser feedback via the local bridge.

Options:
  --ticket TICKET       Jira ticket id (e.g. LOAN-12345); also parsed from Jira URLs
  --prompt-file PATH    Read planning prompt from a file (safe for parentheses, quotes, etc.)
  --no-handoff          Plan/review only; do not spawn agent-write when approved
  --replan              Clear approval and start a fresh planning session
  -h, --help            Show this help

Ticket ID is inferred from the prompt (Jira URL or LOAN-12345 token) or current branch
when omitted.

IMPORTANT — shell quoting:
  Long prompts with (parentheses), $variables, or ! history must be quoted or passed via
  --prompt-file / stdin. Unquoted text makes zsh fail before agent-plan runs:
    zsh: parse error near ')'

Examples:
  agent-plan --ticket LOAN-14770 --prompt-file ~/notes/escrow-groom.md
  agent-plan --ticket LOAN-14770 <<'EOF'
  Impact analysis for escrow disbursement (SQS consumer) ...
  EOF
  agent-plan 'https://moneylion.atlassian.net/browse/LOAN-14770. Pre-groom notes: ...'

Plan storage (AGENT_PLAN_STORE):
  documents  ~/Documents/agent-commands/plans/<TICKET>/  [default]
  repo       docs/plans/<TICKET>/ in the current worktree

Related: agent-handoff [TICKET]   agent-write [--plan PATH] [prompt...]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-handoff)
            cat <<'EOF'
Usage: agent-handoff [TICKET]

Spawn agent-write for an already-approved plan (no planner re-entry).
Requires plan.md and .approved under the configured plan store.

Ticket ID is inferred from the current branch when omitted.

Related: agent-plan --help   agent-write --help
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-write)
            cat <<'EOF'
Usage: agent-write [options] [prompt...]

Implementation agent (cursor-agent, claude-sonnet-5-max). Implements approved plans
and drafts PRs via /implement. Writes tests via /create-tests.

Options:
  --plan PATH    Load an approved plan from PATH (also prepends implement prompt)
  -h, --help     Show this help

Examples:
  agent-write 'Implement the refund status endpoint'
  agent-write --plan ~/Documents/agent-commands/plans/LOAN-12345/plan.md

Related: agent-plan [TICKET]   agent-handoff [TICKET]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-review)
            cat <<'EOF'
Usage: agent-review [prompt...]

Code review & audit (cursor-agent, claude-opus-5-thinking-max). Read-only quality
gate with convergence rule — approves when code is good enough to stop the loop.
Audits tests against /create-tests when test files are in scope.

Runs /code-review with gh stack view by default when no extra prompt is given.

Options:
  -h, --help     Show this help

Related: agent-plan [TICKET]   agent-write [--plan PATH] [prompt...]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
    esac
}

_agent_cmds_parse() {
    python3 "${AGENT_COMMANDS_HOME}/cli_parse.py" "$@"
}

_agent_cmds_lifecycle() {
    python3 "${AGENT_COMMANDS_HOME}/plan_lifecycle.py" "$@"
}

_agent_cmds_render_prompt() {
    python3 "${AGENT_COMMANDS_HOME}/prompt_render.py" render "$@"
}

_agent_cmds_apply_parse() {
    local cmd="$1"
    local parsed="$2"
    if [[ "$(_agent_cmds_json_yes "$parsed" help)" == yes ]]; then
        _agent_cmds_usage "$cmd"
        return 2
    fi
    local error
    error="$(printf '%s' "$parsed" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("error") or "")')"
    if [[ -n "$error" ]]; then
        echo "$error" >&2
        return 1
    fi
    return 0
}

_agent_cmds_print_messages() {
    local json="$1"
    printf '%s' "$json" | python3 -c 'import json,sys; [print(m) for m in json.load(sys.stdin).get("messages",[])]'
}

_agent_cmds_json_yes() {
    local json="$1" key="$2"
    printf '%s' "$json" | python3 -c "import json,sys; print('yes' if json.load(sys.stdin).get('$key') else 'no')"
}

_agent_cmds_json_option() {
    local json="$1" key="$2"
    printf '%s' "$json" | python3 -c "import json,sys; v=json.load(sys.stdin).get('options',{}).get('$key',''); print('yes' if v is True else 'no' if v is False else v)"
}

_agent_cmds_json_context_field() {
    local json="$1" field="$2"
    printf '%s' "$json" | python3 -c "import json,sys; print(json.load(sys.stdin)['context']['$field'])"
}

_agent_cmds_load_prompts_from_parse() {
    local parsed="$1"
    reply=()
    eval "$(printf '%s' "$parsed" | python3 -c 'import json,sys,shlex; [print(f"reply+=({shlex.quote(p)})") for p in json.load(sys.stdin).get("prompts",[])]')"
}

_agent_cmds_is_ticket() {
    [[ "$1" =~ '^[A-Z][A-Z0-9]+-[0-9]+$' ]]
}

_agent_cmds_resolve_ticket() {
    local ticket_flag="${1:-}"
    shift
    local -a py_args=(resolve-ticket)
    [[ -n "$ticket_flag" ]] && py_args+=(--ticket "$ticket_flag")
    py_args+=("$@")
    _agent_cmds_lifecycle "${py_args[@]}" 2>/dev/null
}

_agent_cmds_spawn_implementation() {
    local ticket_id="$1"
    local plan_path="$2"

    if [[ ! -f "$plan_path" ]]; then
        echo "-> Plan file not found at ${plan_path}; skipping automatic handoff." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 0
    fi

    if ! orca status --json >/dev/null 2>&1; then
        echo "-> Orca is not running; skipping automatic handoff." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 0
    fi

    if [[ ! -f "${AGENT_COMMANDS_HOME}/orca_adapter.py" ]]; then
        echo "Error: orca_adapter.py not found at ${AGENT_COMMANDS_HOME}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Spawning implementation agent in a new Orca terminal..."
    local spawn_json handle
    if ! spawn_json="$(
        python3 "${AGENT_COMMANDS_HOME}/orca_adapter.py" spawn-write \
            --ticket "$ticket_id" \
            --plan "$plan_path" 2>&1
    )"; then
        echo "Error: ${spawn_json}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    handle="$(
        printf '%s' "$spawn_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("terminalHandle",""))' 2>/dev/null
    )"
    if [[ -z "$handle" ]]; then
        echo "Error: Could not parse Orca terminal handle." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Handoff sent to Orca terminal ${handle}"
}

agent-handoff() {
    _agent_cmds_hint "hint: agent-handoff [TICKET]  ·  agent-handoff --help"

    local parsed
    parsed="$(_agent_cmds_parse handoff "$@")" || return 1
    _agent_cmds_apply_parse agent-handoff "$parsed" || return $?

    local TICKET_ID
    TICKET_ID="$(_agent_cmds_json_option "$parsed" ticket)"

    if [[ -z "$TICKET_ID" ]] && ! TICKET_ID="$(_agent_cmds_resolve_ticket)"; then
        read -r "TICKET_ID?Enter ticket ID (e.g., LOAN-12345): "
        if [[ -z "$TICKET_ID" ]]; then
            echo "Error: A ticket ID is required." >&2
            return 1
        fi
    fi

    local check_json plan_path
    check_json="$(_agent_cmds_lifecycle handoff-check "$TICKET_ID")" || return 1
    _agent_cmds_print_messages "$check_json"
    plan_path="$(_agent_cmds_json_context_field "$check_json" planPath)"
    _agent_cmds_spawn_implementation "$TICKET_ID" "$plan_path"
}

agent-plan() {
    if [[ "${AGENT_COMMANDS_VERSION:-}" != "2026-08-12.6" ]] || ! typeset -f _agent_cmds_parse >/dev/null 2>&1; then
        echo "Error: stale agent-commands shell session. Run: source ~/.zshrc" >&2
        return 1
    fi

    _agent_cmds_hint "hint: quote long prompts, or use --prompt-file / stdin  ·  agent-plan --help"

    local parsed
    parsed="$(_agent_cmds_parse plan "$@")" || return 1
    _agent_cmds_apply_parse agent-plan "$parsed" || return $?

    local TICKET_ID PROMPT_FILE AUTO_HANDOFF=1 FORCE_REPLAN=0
    local -a PLAN_ARGS=() START_ARGS=()

    TICKET_ID="$(_agent_cmds_json_option "$parsed" ticket)"
    PROMPT_FILE="$(_agent_cmds_json_option "$parsed" promptFile)"
    [[ "$(_agent_cmds_json_option "$parsed" noHandoff)" == yes ]] && AUTO_HANDOFF=0
    [[ "$(_agent_cmds_json_option "$parsed" replan)" == yes ]] && FORCE_REPLAN=1
    _agent_cmds_load_prompts_from_parse "$parsed"
    PLAN_ARGS=("${reply[@]}")

    if [[ -n "$PROMPT_FILE" ]]; then
        if [[ ! -f "$PROMPT_FILE" ]]; then
            echo "Error: prompt file not found: ${PROMPT_FILE}" >&2
            return 1
        fi
        PLAN_ARGS+=("$(<"$PROMPT_FILE")")
    fi

    if [[ ${#PLAN_ARGS[@]} -eq 0 ]] && [[ ! -t 0 ]]; then
        local stdin_prompt
        stdin_prompt="$(cat)"
        if [[ -n "$stdin_prompt" ]]; then
            PLAN_ARGS=("$stdin_prompt")
        fi
    fi

    if [[ -z "$TICKET_ID" ]]; then
        if TICKET_ID="$(_agent_cmds_resolve_ticket "" "${PLAN_ARGS[@]}")"; then
            echo "-> Resolved ticket ID: ${TICKET_ID}"
        else
            read -r "TICKET_ID?Enter ticket ID (e.g., LOAN-12345): "
            if [[ -z "$TICKET_ID" ]]; then
                echo "Error: A ticket ID is required to generate the plan structure." >&2
                return 1
            fi
        fi
    fi

    if ! _agent_cmds_is_ticket "$TICKET_ID"; then
        echo "Error: '${TICKET_ID}' is not a valid ticket id (expected LOAN-12345)." >&2
        echo "   Use --ticket LOAN-12345 or include a Jira browse URL in the prompt." >&2
        return 1
    fi

    START_ARGS=(start "$TICKET_ID")
    [[ $FORCE_REPLAN -eq 1 ]] && START_ARGS+=(--replan)

    local start_json prompt post_json
    start_json="$(_agent_cmds_lifecycle "${START_ARGS[@]}")" || return 1
    _agent_cmds_print_messages "$start_json"

    if [[ "$(_agent_cmds_json_yes "$start_json" alreadyApproved)" == yes ]]; then
        if [[ $AUTO_HANDOFF -eq 1 ]]; then
            agent-handoff "$TICKET_ID"
            return $?
        fi
        echo "   Run agent-handoff ${TICKET_ID} to spawn implementation, or agent-plan --replan ${TICKET_ID} to plan again."
        return 0
    fi

    prompt="$(printf '%s' "$start_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["prompt"])')"

    cursor-agent --plan --model gpt-5.6-sol-max "$prompt" "${PLAN_ARGS[@]}"
    local plan_exit=$?
    if [[ $plan_exit -ne 0 ]]; then
        return $plan_exit
    fi

    local -a POST_ARGS=(post-plan "$TICKET_ID")
    [[ $AUTO_HANDOFF -eq 1 ]] && POST_ARGS+=(--auto-handoff)
    post_json="$(_agent_cmds_lifecycle "${POST_ARGS[@]}")" || return 1
    _agent_cmds_print_messages "$post_json"

    if [[ "$(_agent_cmds_json_yes "$post_json" shouldHandoff)" == yes ]]; then
        AGENT_PLAN_QUIET=1 agent-handoff "$TICKET_ID"
    fi
}

agent-write() {
    _agent_cmds_hint "hint: agent-write [--plan PATH] [prompt...]  ·  agent-write --help"

    local parsed
    parsed="$(_agent_cmds_parse write "$@")" || return 1
    _agent_cmds_apply_parse agent-write "$parsed" || return $?

    local PLAN_PATH
    local -a args=()
    PLAN_PATH="$(_agent_cmds_json_option "$parsed" plan)"
    _agent_cmds_load_prompts_from_parse "$parsed"
    args=("${reply[@]}")

    local WRITE_PROMPT_CONTENT
    local -a render_args=(write)
    if [[ -n "$PLAN_PATH" ]]; then
        PLAN_PATH="$(python3 -c "import os; print(os.path.abspath('${PLAN_PATH}'))")"
        render_args+=(--plan "$PLAN_PATH")
        if [[ ${#args[@]} -eq 0 ]]; then
            args=("Implement the specifications in ${PLAN_PATH}")
        fi
    fi
    WRITE_PROMPT_CONTENT="$(_agent_cmds_render_prompt "${render_args[@]}")" || return 1

    cursor-agent --model claude-sonnet-5-max "$WRITE_PROMPT_CONTENT" "${args[@]}"
}

agent-review() {
    _agent_cmds_hint "hint: agent-review [prompt...]  ·  agent-review --help"

    local parsed
    parsed="$(_agent_cmds_parse review "$@")" || return 1
    _agent_cmds_apply_parse agent-review "$parsed" || return $?

    local -a args=()
    _agent_cmds_load_prompts_from_parse "$parsed"
    args=("${reply[@]}")

    local PROMPT_CONTENT
    PROMPT_CONTENT="$(_agent_cmds_render_prompt review)" || return 1

    cursor-agent --model claude-opus-5-thinking-max "$PROMPT_CONTENT" "${args[@]}"
}
