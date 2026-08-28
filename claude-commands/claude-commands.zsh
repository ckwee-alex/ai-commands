# Claude Code planning, implementation, review, and Orca handoff commands.
# Source from ~/.zshrc:
#   [[ -f "$HOME/Documents/claude-commands/claude-commands.zsh" ]] && source "$HOME/Documents/claude-commands/claude-commands.zsh"

: "${CLAUDE_COMMANDS_HOME:=$HOME/Documents/claude-commands}"
: "${AI_WORKFLOW_HOME:=$HOME/Documents/ai-workflow}"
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
