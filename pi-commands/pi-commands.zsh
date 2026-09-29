# pi-* commands — Pi on LiteLLM. Source line: repo README Setup.
# LiteLLM auth is handled by `pi`'s own native `/login litellm` (stored in
# ~/.pi/agent/auth.json), not by this file. models.env only carries non-secret
# model/thinking selection, sourced inside the pi-* dispatch subshell only, so
# the interactive shell never holds PI_*. This file itself exports no PI_*
# variable either: the adapter home lives in a private shell variable and is
# exported as PI_COMMANDS_HOME only inside that subshell. claude-commands.zsh never
# reads models.env. Details: pi-commands/README.md

_pi_cmds_home="${PI_COMMANDS_HOME:-$HOME/Documents/ai-commands/pi-commands}"
: "${AI_WORKFLOW_HOME:=$HOME/Documents/ai-commands/workflow}"
export AI_WORKFLOW_HOME

_pi_cmds_hint() {
    [[ -n "$PI_COMMANDS_QUIET" ]] && return 0
    print -u2 -- "$1"
}

_pi_cmds_dispatch() {
    local subcommand="$1"
    shift
    # --help never needs the gateway: hand it to the runner's argparse (the one
    # copy of the usage text) before models.env is read. Stop at a literal `--`
    # so `pi-plan -- --help` passes --help through as prompt text, matching
    # argparse's own end-of-options semantics instead of pre-empting them.
    local arg
    for arg in "$@"; do
        [[ "$arg" == "--" ]] && break
        if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
            (
                export PI_COMMANDS_HOME="$_pi_cmds_home"
                exec python3 "${PI_COMMANDS_HOME}/pi_runner.py" "$subcommand" --help
            )
            return $?
        fi
    done
    # Load models.env in a subshell so PI_* reach only this pi child — never
    # the interactive shell, and never anything else you start from it.
    # `exec` keeps the child on our stdin/tty, so interactive Pi still works.
    (
        export PI_COMMANDS_HOME="$_pi_cmds_home"
        local env_file="${PI_COMMANDS_HOME}/models.env"
        if [[ -f "$env_file" ]]; then
            set -a
            source "$env_file"
            set +a
        fi
        exec python3 "${PI_COMMANDS_HOME}/pi_runner.py" "$subcommand" "$@"
    )
}

pi-handoff() {
    _pi_cmds_hint "hint: pi-handoff [TICKET]  ·  pi-handoff --help"
    _pi_cmds_dispatch handoff "$@"
}

pi-plan-status() {
    _pi_cmds_dispatch status "$@"
}

pi-plan() {
    _pi_cmds_hint "hint: quote long prompts, or use --prompt-file / stdin  ·  pi-plan --help"
    _pi_cmds_dispatch plan "$@"
}

pi-write() {
    _pi_cmds_hint "hint: pi-write [--plan PATH] [prompt...]  ·  pi-write --help"
    _pi_cmds_dispatch write "$@"
}

pi-review() {
    _pi_cmds_hint "hint: pi-review [prompt...]  ·  pi-review --help"
    _pi_cmds_dispatch review "$@"
}
