# claude-* commands — Claude Enterprise. Source line: repo README Setup.
# Isolation: this wrapper leaves pi-commands/models.env unread. Details: claude-commands/README.md

: "${CLAUDE_COMMANDS_HOME:=$HOME/Documents/ai-commands/claude-commands}"
: "${AI_WORKFLOW_HOME:=$HOME/Documents/ai-commands/workflow}"
export CLAUDE_COMMANDS_HOME AI_WORKFLOW_HOME

_claude_cmds_dispatch() {
    python3 "${CLAUDE_COMMANDS_HOME}/claude_runner.py" "$@"
}

claude-plan() {
    _claude_cmds_dispatch plan "$@"
}

claude-write() {
    _claude_cmds_dispatch write "$@"
}

claude-review() {
    _claude_cmds_dispatch review "$@"
}

claude-handoff() {
    _claude_cmds_dispatch handoff "$@"
}

claude-plan-status() {
    _claude_cmds_dispatch status "$@"
}
