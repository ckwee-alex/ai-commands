# pi-* commands — Pi on LiteLLM. Source line: repo README Setup.
# Isolation: litellm.env is sourced inside the pi-* dispatch subshell only, so the
# interactive shell never holds LITELLM_*/PI_*. claude-commands.zsh never reads it.
# Details: pi-commands/README.md

: "${PI_COMMANDS_HOME:=$HOME/Documents/ai-commands/pi-commands}"
: "${AI_WORKFLOW_HOME:=$HOME/Documents/ai-commands/workflow}"
export PI_COMMANDS_HOME AI_WORKFLOW_HOME

_pi_cmds_hint() {
    [[ -n "$PI_COMMANDS_QUIET" ]] && return 0
    print -u2 -- "$1"
}

_pi_cmds_usage() {
    local cmd="$1"
    case "$cmd" in
        pi-plan)
            cat <<'EOF'
Usage: pi-plan [options] [--ticket TICKET] [prompt...]

Architectural planning (pi --provider litellm). Writes plan.md + plan.html, opens
HTML review in Orca, and stays available for native HTML/markdown annotations.

Options:
  --ticket TICKET       Jira ticket id (e.g. LOAN-12345); also parsed from Jira URLs
  --prompt-file PATH    Read planning prompt from a file (safe for parentheses, quotes, etc.)
  --prompt TEXT         Prompt text; repeatable. Use --prompt=-text for text starting with -
  --no-handoff          Plan/review only; do not spawn pi-write when approved
  --replan              Clear approval and start a fresh planning session
  -h, --help            Show this help

Ticket ID is inferred from the prompt (Jira URL or LOAN-12345 token) or current branch
when omitted.

Model/thinking: PI_PLAN_MODEL / PI_PLAN_THINKING in litellm.env. Isolation and
unsandboxed tools: pi-commands/README.md.

Examples:
  pi-plan --ticket LOAN-14770 --prompt-file ~/notes/escrow-groom.md
  pi-plan 'https://moneylion.atlassian.net/browse/LOAN-14770. Pre-groom notes: ...'

Plan storage:
  ~/Documents/ai-commands/workflow/plans/<TICKET>/  (shared with claude-commands)

Modes:
  interactive  default in a real terminal — native pi REPL (steer, answer questions)
  stream       PI_COMMANDS_FORCE_STREAM=1 or non-tty — `--mode json` events, logged to
               plans/<TICKET>/pi-{plan,write,review}-*.log

Related: pi-plan-status TICKET   pi-handoff [TICKET]   pi-write [--plan PATH] [prompt...]
Set PI_COMMANDS_QUIET=1 to hide one-line hints.
EOF
            ;;
        pi-handoff)
            cat <<'EOF'
Usage: pi-handoff [TICKET]

Pinned handoff: starts pi-write for an approved plan (plan.md + .approved). See
pi-commands/README.md.

Ticket ID is inferred from the current branch when omitted.

Related: pi-plan --help   pi-write --help
Set PI_COMMANDS_QUIET=1 to hide one-line hints.
EOF
            ;;
        pi-write)
            cat <<'EOF'
Usage: pi-write [options] [prompt...]

Implementation agent (pi --provider litellm, PI_WRITE_MODEL). Implements approved
plans and drafts PRs via /implement. Writes tests via /create-tests.

Options:
  --plan PATH        Load an approved plan from PATH (also prepends implement prompt)
  --prompt-file PATH Read prompt from a file
  --prompt TEXT      Prompt text; repeatable
  -h, --help         Show this help

Examples:
  pi-write 'Implement the refund status endpoint'
  pi-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md

Related: pi-plan [TICKET]   pi-handoff [TICKET]
Set PI_COMMANDS_QUIET=1 to hide one-line hints.
EOF
            ;;
        pi-review)
            cat <<'EOF'
Usage: pi-review [--plan PATH] [prompt...]

Code review & audit (pi --provider litellm, PI_REVIEW_MODEL). Read-only quality gate
with convergence rule — approves when code is good enough to stop the loop. Audits
tests against /create-tests when test files are in scope.

Runs Pi with `--tools read,grep,find,ls` — no bash, so no git/gh; Pi reviews the
working tree directly. Pi itself is unsandboxed (pi-commands/README.md).

Options:
  --plan PATH    Review against the approved plan
  -h, --help     Show this help

Related: pi-plan [TICKET]   pi-write [--plan PATH] [prompt...]
Set PI_COMMANDS_QUIET=1 to hide one-line hints.
EOF
            ;;
        pi-plan-status)
            cat <<'EOF'
Usage: pi-plan-status TICKET

Show plan lifecycle state: artifacts and stream-mode run logs.

Options:
  --json    Machine-readable output
  -h, --help  Show this help
EOF
            ;;
    esac
}

_pi_cmds_dispatch() {
    local subcommand="$1"
    local usage_cmd="$2"
    shift 2
    # --help never needs the gateway: answer it here, before any env is loaded.
    local arg
    for arg in "$@"; do
        if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
            _pi_cmds_usage "$usage_cmd"
            return 0
        fi
    done
    # Load litellm.env in a subshell so LITELLM_*/PI_* reach only this pi child —
    # never the interactive shell, and never anything else you start from it.
    # `exec` keeps the child on our stdin/tty, so interactive Pi still works.
    (
        local env_file="${PI_COMMANDS_HOME}/litellm.env"
        if [[ -f "$env_file" ]]; then
            set -a
            source "$env_file"
            set +a
        fi
        exec python3 "${PI_COMMANDS_HOME}/pi_runner.py" "$subcommand" "$@"
    )
    local rc=$?
    [[ $rc -eq 2 ]] && _pi_cmds_usage "$usage_cmd"
    return $rc
}

pi-handoff() {
    _pi_cmds_hint "hint: pi-handoff [TICKET]  ·  pi-handoff --help"
    _pi_cmds_dispatch handoff pi-handoff "$@"
}

pi-plan-status() {
    _pi_cmds_dispatch status pi-plan-status "$@"
}

pi-plan() {
    _pi_cmds_hint "hint: quote long prompts, or use --prompt-file / stdin  ·  pi-plan --help"
    _pi_cmds_dispatch plan pi-plan "$@"
}

pi-write() {
    _pi_cmds_hint "hint: pi-write [--plan PATH] [prompt...]  ·  pi-write --help"
    _pi_cmds_dispatch write pi-write "$@"
}

pi-review() {
    _pi_cmds_hint "hint: pi-review [prompt...]  ·  pi-review --help"
    _pi_cmds_dispatch review pi-review "$@"
}
