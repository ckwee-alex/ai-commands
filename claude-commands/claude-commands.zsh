# claude-* commands — Claude Enterprise. Source line: repo README Setup.

: "${CLAUDE_COMMANDS_HOME:=$HOME/Documents/ai-commands/claude-commands}"
: "${AI_WORKFLOW_HOME:=$HOME/Documents/ai-commands/workflow}"
export CLAUDE_COMMANDS_HOME AI_WORKFLOW_HOME

_claude_cmds_dispatch() {
    python3.15 "${CLAUDE_COMMANDS_HOME}/claude_runner.py" "$@"
}

claude-plan() {
    _claude_cmds_dispatch plan "$@"
}

claude-write() {
    _claude_cmds_dispatch write "$@"
}

# claude-delegate TICKET [prompt...]: claude-write on the ticket's plan, implemented by a
# Sonnet `implementer` subagent with the advisor on (see DELEGATE_* in claude_runner.py).
claude-delegate() {
    if [[ -z "$1" || "$1" == -* ]]; then
        echo "usage: claude-delegate TICKET [prompt...]" >&2
        return 2
    fi
    local plan="${AI_WORKFLOW_HOME}/plans/$1/plan.md"
    if [[ ! -f "$plan" ]]; then
        echo "claude-delegate: no plan at $plan" >&2
        return 1
    fi
    CLAUDE_DELEGATE=1 _claude_cmds_dispatch write --plan "$plan" "${@:2}"
}

claude-handoff() {
    _claude_cmds_dispatch handoff "$@"
}

claude-plan-status() {
    _claude_cmds_dispatch status "$@"
}
