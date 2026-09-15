# agent-plan / agent-write / agent-review / agent-handoff — Orca cursor-agent routing
# Source from ~/.zshrc:
#   [[ -f "$HOME/Documents/agent-commands/agent-commands.zsh" ]] && source "$HOME/Documents/agent-commands/agent-commands.zsh"
#
# Feedback bridge: automations register sessions via feedback_bridge.py; Orca native
# HTML/markdown annotation routes feedback to the terminal. See AUTOMATIONS.md.

: "${AGENT_COMMANDS_HOME:=$HOME/Documents/agent-commands}"
: "${ORCA_FEEDBACK_BRIDGE:=$HOME/Documents/orca-feedback-bridge/feedback_bridge.py}"
# documents (default) = ~/Documents/agent-commands/plans/<TICKET>/  — survives worktree deletion
# repo                  = docs/plans/<TICKET>/ under the current repo worktree
: "${AGENT_COMMANDS_PLAN_STORE:=documents}"
export AGENT_COMMANDS_PLAN_STORE

_agent_cmds_require_loaded() {
    if ! typeset -f _agent_cmds_parse >/dev/null 2>&1; then
        echo "Error: agent-commands not loaded. Run: source ~/.zshrc" >&2
        return 1
    fi
}

_agent_cmds_use_stream_mode() {
  [[ -n "$AGENT_COMMANDS_FORCE_STREAM" ]] || ! [[ -t 1 && -e /dev/tty ]]
}

_agent_cmds_hint() {
    [[ -n "$AGENT_COMMANDS_QUIET" ]] && return 0
    print -u2 -- "$1"
}

_agent_cmds_usage() {
    local cmd="$1"
    case "$cmd" in
        agent-plan)
            cat <<'EOF'
Usage: agent-plan [options] [--ticket TICKET] [prompt...]

Architectural planning (cursor-agent --plan). Writes plan.md + plan.html, opens HTML
review in Orca, and stays available for native HTML/markdown annotations.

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

Plan storage (AGENT_COMMANDS_PLAN_STORE):
  documents  ~/Documents/agent-commands/plans/<TICKET>/  [default]
  repo       docs/plans/<TICKET>/ in the current worktree

Modes:
  interactive  default in a real terminal — native cursor-agent REPL (steer, answer questions)
  stream       AGENT_COMMANDS_FORCE_STREAM=1 or non-tty — logs to plans/<TICKET>/agent-run-*.log

Related: agent-plan-status TICKET   agent-handoff [TICKET]   agent-write [--plan PATH] [prompt...]
Set AGENT_COMMANDS_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-handoff)
            cat <<'EOF'
Usage: agent-handoff [TICKET]

Spawn agent-write for an already-approved plan (no planner re-entry).
Requires plan.md and .approved under the configured plan store.

Ticket ID is inferred from the current branch when omitted.

Related: agent-plan --help   agent-write --help
Set AGENT_COMMANDS_QUIET=1 to hide one-line hints.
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
Set AGENT_COMMANDS_QUIET=1 to hide one-line hints.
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
Set AGENT_COMMANDS_QUIET=1 to hide one-line hints.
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

_agent_cmds_shell_json() {
    python3 "${AGENT_COMMANDS_HOME}/shell_json.py" "$@"
}

_agent_cmds_apply_parse() {
    local cmd="$1"
    local parsed="$2"
    if [[ "$(_agent_cmds_shell_json yes "$parsed" help)" == yes ]]; then
        _agent_cmds_usage "$cmd"
        return 2
    fi
    local error
    error="$(_agent_cmds_shell_json error "$parsed")"
    if [[ -n "$error" ]]; then
        echo "$error" >&2
        return 1
    fi
    return 0
}

_agent_cmds_print_messages() {
    local json="$1"
    _agent_cmds_shell_json messages "$json"
}

_agent_cmds_json_yes() {
    _agent_cmds_shell_json yes "$1" "$2"
}

_agent_cmds_json_option() {
    _agent_cmds_shell_json option "$1" "$2"
}

_agent_cmds_json_context_field() {
    _agent_cmds_shell_json context "$1" "$2"
}

_agent_cmds_load_prompts_from_parse() {
    local parsed="$1"
    reply=()
    eval "$(_agent_cmds_shell_json prompts "$parsed")"
}

_agent_cmds_absorb_stdin_prompt() {
    local -a prompts=("$@")
    if [[ -t 0 ]]; then
        reply=("${prompts[@]}")
        return 0
    fi
    local stdin_prompt
    stdin_prompt="$(cat)"
    if [[ -z "$stdin_prompt" ]]; then
        reply=("${prompts[@]}")
        return 0
    fi
    if [[ ${#prompts[@]} -eq 0 ]]; then
        reply=("$stdin_prompt")
        return 0
    fi
    reply=("${prompts[@]}" "$stdin_prompt")
}

_agent_cmds_run_cursor_agent() {
    # Interactive (default in a real terminal): native cursor-agent REPL — steer, answer
    # questions, continue the session like running `cursor-agent` directly.
    # </dev/tty restores stdin after heredoc/pipe prompts are absorbed by agent-plan.
    #
    # Stream mode (AGENT_COMMANDS_FORCE_STREAM=1 or non-tty): cursor_stream.py with
    # full logging for automation / headless runs.
    if _agent_cmds_use_stream_mode; then
        python3 "${AGENT_COMMANDS_HOME}/cursor_stream.py" -- "$@"
        return $?
    fi
    echo "-> Interactive cursor-agent (type to steer; same as running cursor-agent directly)"
    command cursor-agent "$@" </dev/tty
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

    if [[ ! -f "${AGENT_COMMANDS_HOME}/orca_adapter.py" ]]; then
        echo "Error: orca_adapter.py not found at ${AGENT_COMMANDS_HOME}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Spawning implementation agent in a new Orca terminal..."
    local spawn_json handle spawn_status
    spawn_json="$(
        python3 "${AGENT_COMMANDS_HOME}/orca_adapter.py" spawn-write \
            --ticket "$ticket_id" \
            --plan "$plan_path" 2>&1
    )"
    spawn_status=$?

    # 3 = orca_adapter EXIT_ORCA_DOWN — planning succeeded, only the handoff is unavailable.
    if [[ $spawn_status -eq 3 ]]; then
        echo "-> ${spawn_json}; skipping automatic handoff." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 0
    fi

    if [[ $spawn_status -ne 0 ]]; then
        echo "Error: ${spawn_json}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    handle="$(_agent_cmds_shell_json field "$spawn_json" terminalHandle 2>/dev/null)"
    if [[ -z "$handle" ]]; then
        echo "Error: Could not parse Orca terminal handle." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Handoff sent to Orca terminal ${handle}"
}

agent-handoff() {
    _agent_cmds_require_loaded || return 1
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

agent-plan-status() {
    _agent_cmds_require_loaded || return 1
    local TICKET_ID="${1:-}"
    if [[ -z "$TICKET_ID" ]]; then
        cat <<'EOF' >&2
Usage: agent-plan-status TICKET

Show plan lifecycle state: artifacts, running cursor-agent PIDs (attached vs orphaned),
bridge sessions, and stream-mode run logs.

Options:
  --json    Machine-readable output (via plan_status.py --json)

Examples:
  agent-plan-status LOAN-14770
  agent-plan-status LOAN-14770 --json
EOF
        return 1
    fi
    python3 "${AGENT_COMMANDS_HOME}/plan_status.py" "$@"
}

agent-plan() {
    _agent_cmds_require_loaded || return 1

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

    # Lone positional ticket + heredoc stdin: promote ticket, absorb stdin as the real prompt.
    if [[ -z "$TICKET_ID" && ${#PLAN_ARGS[@]} -eq 1 ]] && _agent_cmds_is_ticket "${PLAN_ARGS[1]}"; then
        TICKET_ID="${PLAN_ARGS[1]}"
        PLAN_ARGS=()
    fi

    _agent_cmds_absorb_stdin_prompt "${PLAN_ARGS[@]}"
    PLAN_ARGS=("${reply[@]}")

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

    prompt="$(_agent_cmds_shell_json prompt "$start_json")"

    local plan_log_dir
    plan_log_dir="$(_agent_cmds_json_context_field "$start_json" planDir)"
    mkdir -p "$plan_log_dir"
    if _agent_cmds_use_stream_mode; then
        export AGENT_COMMANDS_STREAM_LOG="${plan_log_dir}/agent-run-$(date +%Y%m%d-%H%M%S).log"
        echo "-> Full output log: ${AGENT_COMMANDS_STREAM_LOG}"
        echo "-> Starting cursor-agent (stream mode)..."
    else
        unset AGENT_COMMANDS_STREAM_LOG
        echo "-> Starting cursor-agent (interactive mode)..."
    fi
    _agent_cmds_run_cursor_agent --plan --model gpt-5.6-sol-max "$prompt" "${PLAN_ARGS[@]}"
    local plan_exit=$?
    if [[ $plan_exit -ne 0 ]]; then
        return $plan_exit
    fi

    local -a POST_ARGS=(post-plan "$TICKET_ID")
    [[ $AUTO_HANDOFF -eq 1 ]] && POST_ARGS+=(--auto-handoff)
    post_json="$(_agent_cmds_lifecycle "${POST_ARGS[@]}")" || return 1
    _agent_cmds_print_messages "$post_json"

    if [[ "$(_agent_cmds_json_yes "$post_json" shouldHandoff)" == yes ]]; then
        AGENT_COMMANDS_QUIET=1 agent-handoff "$TICKET_ID"
    fi
}

agent-write() {
    _agent_cmds_require_loaded || return 1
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
        PLAN_PATH="${PLAN_PATH:a}"
        render_args+=(--plan "$PLAN_PATH")
        if [[ ${#args[@]} -eq 0 ]]; then
            args=("Implement the specifications in ${PLAN_PATH}")
        fi
    fi
    WRITE_PROMPT_CONTENT="$(_agent_cmds_render_prompt "${render_args[@]}")" || return 1

    _agent_cmds_run_cursor_agent --model claude-sonnet-5-max "$WRITE_PROMPT_CONTENT" "${args[@]}"
}

agent-review() {
    _agent_cmds_require_loaded || return 1
    _agent_cmds_hint "hint: agent-review [prompt...]  ·  agent-review --help"

    local parsed
    parsed="$(_agent_cmds_parse review "$@")" || return 1
    _agent_cmds_apply_parse agent-review "$parsed" || return $?

    local -a args=()
    _agent_cmds_load_prompts_from_parse "$parsed"
    args=("${reply[@]}")

    local PROMPT_CONTENT
    PROMPT_CONTENT="$(_agent_cmds_render_prompt review)" || return 1

    _agent_cmds_run_cursor_agent --model claude-opus-5-thinking-max "$PROMPT_CONTENT" "${args[@]}"
}
