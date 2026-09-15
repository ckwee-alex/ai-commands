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
    if ! typeset -f _agent_cmds_dispatch >/dev/null 2>&1; then
        echo "Error: agent-commands not loaded. Run: source ~/.zshrc" >&2
        return 1
    fi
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
        agent-plan-status)
            cat <<'EOF'
Usage: agent-plan-status TICKET

Show plan lifecycle state: artifacts, running cursor-agent PIDs (attached vs orphaned),
bridge sessions, and stream-mode run logs.

Options:
  --json    Machine-readable output
  -h, --help  Show this help

Examples:
  agent-plan-status LOAN-14770
  agent-plan-status LOAN-14770 --json
EOF
            ;;
    esac
}

_agent_cmds_dispatch() {
    local runner="$1"
    local usage_cmd="$2"
    shift 2
    _agent_cmds_require_loaded || return 1
    python3 "${AGENT_COMMANDS_HOME}/${runner}" "$@"
    local rc=$?
    [[ $rc -eq 2 ]] && _agent_cmds_usage "$usage_cmd"
    return $rc
}

agent-handoff() {
    _agent_cmds_hint "hint: agent-handoff [TICKET]  ·  agent-handoff --help"
    _agent_cmds_dispatch handoff_runner.py agent-handoff "$@"
}

agent-plan-status() {
    _agent_cmds_dispatch status_runner.py agent-plan-status "$@"
}

agent-plan() {
    _agent_cmds_hint "hint: quote long prompts, or use --prompt-file / stdin  ·  agent-plan --help"
    _agent_cmds_dispatch plan_runner.py agent-plan "$@"
}

agent-write() {
    _agent_cmds_hint "hint: agent-write [--plan PATH] [prompt...]  ·  agent-write --help"
    _agent_cmds_dispatch write_runner.py agent-write "$@"
}

agent-review() {
    _agent_cmds_hint "hint: agent-review [prompt...]  ·  agent-review --help"
    _agent_cmds_dispatch review_runner.py agent-review "$@"
}
