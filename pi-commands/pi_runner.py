#!/usr/bin/env python3
"""Pi coding-agent workflow commands, dispatched against a remote LiteLLM gateway.

This module owns only what differs from claude_runner.py: LiteLLM credentials and
model routing, the `pi` argv, the child environment, and the JSON event renderer.
Everything harness-neutral lives in workflow/runner_common.py.

Credential boundary: this module reads only PI_*/LITELLM_* variables. They reach
the process because pi-commands.zsh sources pi-commands/litellm.env inside the
`pi-*` dispatch subshell — never into the interactive shell. The virtual key is
never placed on argv, and pi_environment() strips it before the Pi child ever
starts; Pi instead resolves `"apiKey": "!print-litellm-key.sh"` in
~/.pi/agent/models.json by running that script, which reads litellm.env itself.
This stops the key from being passively inherited by every subprocess Pi's
`bash` tool spawns during pi-plan/pi-write — it does not stop a deliberate read:
an unsandboxed shell under the same OS user can still `cat` litellm.env or run
print-litellm-key.sh directly. That residual risk is inherent to running Pi
unsandboxed; see pi-commands/README.md for the least-privilege-key mitigation.
claude_runner.py must not import anything from here.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, TextIO

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from workflow.runner_common import (
    TRUTHY,
    WORKFLOW_USER_PROMPT,
    Adapter,
    PhaseInvocation,
    build_parser,
    debug_argv,
    emit,
    handoff_ticket,
    patch_log,
    patch_log_shell_command,
    plan_phase,
    resolve_commands_home,
    review_phase,
    run_interactive,
    run_streamed,
    spawn_handoff,
    status,
    stream_mode,
    write_phase,
)

HARNESS = "pi"
HARNESS_LABEL = "Pi"
THINKING_LEVELS = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
PHASE_THINKING_DEFAULTS = {"plan": "high", "write": "medium", "review": "high"}
# The provider is a constant, not a setting: pi-commands exists to run Pi through
# the LiteLLM gateway and nothing else. A PI_PROVIDER variable in the environment
# is ignored.
PROVIDER = "litellm"
# Pi has no sandbox of its own, so review runs with the read-only allowlist Pi
# documents (`pi --tools read,grep,find,ls`), plus `--no-extensions --no-approve`
# (build_pi_argv) since extensions run arbitrary code regardless of --tools and
# project trust can auto-load project-local ones. `bash` is excluded on purpose:
# it can write files. The price is that `git`/`gh` are unavailable during
# pi-review, which the review template is told about through {{reviewEvidence}}.
REVIEW_TOOLS = "read,grep,find,ls"
REVIEW_EVIDENCE = (
    "Your tools are read-only file access (`read`, `grep`, `find`, `ls`). There is no "
    "shell, so `git`, `gh`, and `/code-review` are unavailable; review the working tree "
    "directly against the approved plan when supplied and repository conventions."
)
# Skill discovery has exactly one home: ~/.pi/agent/settings.json
# ("skills": ["~/.claude/skills"]), written by the wizard's stage 3 and documented
# in the runbook. Pi reads it directly, so argv carries no skill path and editing
# that file is the whole change.

# Adapter-specific --help epilogs. The shell wrapper delegates --help here, so
# this is the only copy of the Pi-specific usage notes.
HELP_NOTES = {
    "plan": (
        "Model/thinking: PI_PLAN_MODEL / PI_PLAN_THINKING in pi-commands/litellm.env.\n"
        "Interactive on a TTY; PI_COMMANDS_FORCE_STREAM=1 or a non-TTY streams `--mode json`\n"
        "events to plans/<TICKET>/pi-plan-*.log. Isolation and unsandboxed tools:\n"
        "pi-commands/README.md."
    ),
    "write": "Model/thinking: PI_WRITE_MODEL / PI_WRITE_THINKING in pi-commands/litellm.env.",
    "review": (
        "Model/thinking: PI_REVIEW_MODEL / PI_REVIEW_THINKING in pi-commands/litellm.env.\n"
        f"Runs Pi with `--tools {REVIEW_TOOLS} --no-extensions --no-approve` — no bash,\n"
        "no git/gh, and no extensions or project-local trust; Pi reviews the working\n"
        "tree directly. Pi itself is unsandboxed (pi-commands/README.md)."
    ),
    "handoff": "Pinned: always starts pi-write for the approved plan.",
}


def commands_home() -> Path:
    return resolve_commands_home(os.environ.get("PI_COMMANDS_HOME", ""), "pi-commands")


def use_stream_mode() -> bool:
    return stream_mode(os.environ.get("PI_COMMANDS_FORCE_STREAM", ""))


def patch_log_command(plan_path: str) -> str:
    return patch_log_shell_command(commands_home() / "pi_runner.py", plan_path)


def adapter() -> Adapter:
    return Adapter(
        name=HARNESS,
        label=HARNESS_LABEL,
        log_root=commands_home() / "logs",
        patch_log_command=patch_log_command,
        review_evidence=REVIEW_EVIDENCE,
    )


# --- LiteLLM configuration ------------------------------------------------------


@dataclass(frozen=True)
class PhaseConfig:
    """The gateway settings one phase needs, validated once at the entry point."""

    model: str
    thinking: str


def _require_env(name: str, *, hint: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(
            f"Missing {name}. {hint}\n"
            "   Copy pi-commands/litellm.env.example to pi-commands/litellm.env and "
            "fill it in. See docs/pi-litellm-setup-runbook.md."
        )
    return value


def litellm_base_url() -> str:
    return _require_env(
        "LITELLM_BASE_URL",
        hint="Set it to the remote LiteLLM gateway root (models.json points here).",
    )


def litellm_virtual_key() -> str:
    return _require_env(
        "LITELLM_VIRTUAL_KEY",
        hint="Set it to the least-privilege LiteLLM virtual key issued for Pi.",
    )


def phase_model(phase: str) -> str:
    env_name = f"PI_{phase.upper()}_MODEL"
    return _require_env(
        env_name,
        hint=f"Set it to the exact LiteLLM model_name alias to use for pi-{phase}.",
    )


def phase_thinking(phase: str) -> str:
    env_name = f"PI_{phase.upper()}_THINKING"
    default = PHASE_THINKING_DEFAULTS.get(phase, "medium")
    value = os.environ.get(env_name, "").strip() or default
    if value not in THINKING_LEVELS:
        raise SystemExit(
            f"Invalid {env_name}={value!r}. Choose one of: {', '.join(sorted(THINKING_LEVELS))}."
        )
    return value


def litellm_phase_config(phase: str) -> PhaseConfig:
    """Fail before any side effect (meta.json, logs, prompts) when config is missing.

    The URL is only consumed by models.json, and the key only by
    print-litellm-key.sh (models.json's apiKey command), but both must exist for
    the run to be able to succeed. Each command calls this exactly once and
    threads the result through to `run_pi`.
    """
    litellm_base_url()
    litellm_virtual_key()
    return PhaseConfig(model=phase_model(phase), thinking=phase_thinking(phase))


# --- argv and environment -------------------------------------------------------


def build_pi_argv(
    *,
    binary: str,
    model: str,
    thinking: str,
    system_prompt: str,
    user_prompt: str,
    tools: str | None = None,
    stream: bool = False,
) -> list[str]:
    # No --api-key: the secret would show in `ps`. Pi resolves models.json's
    # `"apiKey": "!print-litellm-key.sh"` by running that script itself, which reads
    # litellm.env directly — the key never needs to be in this child's environment.
    argv = [
        binary,
        "--provider",
        PROVIDER,
        "--model",
        model,
        "--thinking",
        thinking,
    ]
    if tools:
        # --tools only allowlists model-callable tools; it does not stop extension
        # auto-discovery or project-local trust, and Pi extensions run arbitrary
        # code with full user permissions. A restricted run (review) must disable
        # both, or its read-only guarantee is not real.
        argv.extend(["--tools", tools, "--no-extensions", "--no-approve"])
    if stream:
        argv.extend(["--print", "--mode", "json"])
    # --tools takes a single value, but keep the prompt pinned behind
    # --append-system-prompt regardless — the same swallowing hazard documented in
    # claude_runner.build_claude_argv applies to any flag order change here.
    argv.extend(["--append-system-prompt", system_prompt, user_prompt])
    return argv


# Variable prefixes the Pi child must never inherit. CLAUDE_* is Claude Code's own
# configuration (including its Enterprise login state); ANTHROPIC_* is a direct
# Anthropic credential or base URL. Pi reaches Anthropic models only through the
# LiteLLM gateway, so neither has a legitimate use in this child, and stripping
# both keeps the Enterprise side of the credential boundary prefix-independent.
PI_CHILD_STRIPPED_PREFIXES = ("CLAUDE_", "ANTHROPIC_")
# LITELLM_VIRTUAL_KEY is read once here (by litellm_phase_config, to fail fast on
# a missing value) but must not reach the Pi child's own environment: without
# this, every subprocess Pi's `bash` tool spawns during plan/write would passively
# inherit the gateway key too. models.json's apiKey resolves the key itself via
# print-litellm-key.sh, which reads litellm.env directly — Pi never needs this
# variable in its process environment. This closes passive inheritance only: an
# unsandboxed shell can still deliberately read litellm.env or run that script
# itself (see the script's own header comment and pi-commands/README.md).
PI_CHILD_STRIPPED_NAMES = ("LITELLM_VIRTUAL_KEY",)


def pi_environment() -> dict[str, str]:
    # Defense in depth: pi-commands.zsh scopes litellm.env to this child, but a
    # user may still have CLAUDE_*/ANTHROPIC_* exported by hand. Strip them so they
    # cannot influence Pi. claude_environment() does the reverse for LITELLM_*/PI_*.
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(PI_CHILD_STRIPPED_PREFIXES) and k not in PI_CHILD_STRIPPED_NAMES
    }


# --- stream events (schema: pi docs/json.md, AgentSessionEvent) -----------------


def render_stream_event(event: dict[str, Any], state: dict[str, bool], log: TextIO | None) -> None:
    event_type = event.get("type")
    if event_type == "session":
        emit(f"-> Pi started (cwd={event.get('cwd', 'unknown')})", log)
        return
    if event_type == "message_update":
        inner = event.get("assistantMessageEvent") or {}
        if inner.get("type") == "text_delta":
            emit(inner.get("delta", ""), log, end="")
        return
    if event_type == "tool_execution_start":
        emit(f"\n-> Tool: {event.get('toolName', 'unknown')}", log)
        return
    if event_type == "tool_execution_end":
        if event.get("isError"):
            emit(f"-> Tool error: {event.get('toolName', 'unknown')}", log)
        return
    if event_type == "agent_end":
        emit("\n-> Pi finished", log)


# --- running Pi -----------------------------------------------------------------


def run_pi(
    *,
    prompt: str,
    config: PhaseConfig,
    log_path: Path | None = None,
    tools: str | None = None,
    user_prompt: str = WORKFLOW_USER_PROMPT,
) -> int:
    stream = use_stream_mode()
    command = build_pi_argv(
        binary=os.environ.get("PI_BIN", "pi"),
        model=config.model,
        thinking=config.thinking,
        system_prompt=prompt,
        user_prompt=user_prompt,
        tools=tools,
        stream=stream,
    )
    debug_argv(command, enabled=os.environ.get("PI_COMMANDS_DEBUG", "").lower() in TRUTHY)
    env = pi_environment()
    if not stream:
        print(f"-> Interactive Pi ({PROVIDER}/{config.model}, thinking={config.thinking})")
        return run_interactive(command, env, harness_label=HARNESS_LABEL)
    return run_streamed(
        command,
        env,
        harness_label=HARNESS_LABEL,
        log_path=log_path,
        render_event=render_stream_event,
    )


def _run_phase(invocation: PhaseInvocation, *, config: PhaseConfig) -> int:
    return run_pi(
        prompt=invocation.system_prompt,
        config=config,
        log_path=invocation.log_path,
        tools=REVIEW_TOOLS if invocation.phase == "review" else None,
        user_prompt=invocation.user_prompt,
    )


# --- commands -------------------------------------------------------------------


def run_plan(args: argparse.Namespace) -> int:
    # Config first, before the plan store is consulted: every path through the plan
    # flow needs the gateway (a fresh plan runs Pi, an approved plan hands off to
    # pi-write, --replan unlinks .approved). A missing setting therefore fails
    # here, naming the variable, before any side effect or spawned terminal.
    config = litellm_phase_config("plan")
    return plan_phase(
        args, adapter(), run_phase=partial(_run_phase, config=config), handoff=run_handoff_for
    )


def run_write(args: argparse.Namespace) -> int:
    config = litellm_phase_config("write")
    return write_phase(args, adapter(), run_phase=partial(_run_phase, config=config))


def run_review(args: argparse.Namespace) -> int:
    config = litellm_phase_config("review")
    return review_phase(args, adapter(), run_phase=partial(_run_phase, config=config))


def run_handoff_for(ticket: str) -> int:
    """Pinned: an approved plan under pi-commands always hands off to pi-write.

    The spawned Orca terminal sources litellm.env through pi-commands.zsh and runs
    pi-write, so the *write* phase settings are what it needs. They are checked
    here, in the terminal the user is looking at, so a missing PI_WRITE_MODEL is
    reported by name before any terminal is opened.
    """
    litellm_phase_config("write")
    return spawn_handoff(ticket, write_command="pi-write")


def run_handoff(args: argparse.Namespace) -> int:
    return run_handoff_for(handoff_ticket(args))


def parser() -> argparse.ArgumentParser:
    return build_parser(
        HARNESS,
        {
            "plan": run_plan,
            "write": run_write,
            "review": run_review,
            "handoff": run_handoff,
            "status": partial(status, adapter=adapter()),
            "patch-log": patch_log,
        },
        notes=HELP_NOTES,
    )


def main() -> int:
    args = parser().parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
