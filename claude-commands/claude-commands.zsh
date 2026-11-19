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

claude-delegate() {
    _claude_cmds_dispatch delegate "$@"
}

claude-plan-status() {
    _claude_cmds_dispatch status "$@"
}
