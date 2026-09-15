#!/usr/bin/env python3
"""Pi coding-agent workflow commands, dispatched against a remote LiteLLM gateway.

This module owns only what differs from claude_runner.py: LiteLLM credentials and
model routing, the `pi` argv, the child environment, and the JSON event renderer.
Everything harness-neutral lives in workflow/runner_common.py.

Credential boundary: this module reads only PI_*/LITELLM_* variables. They reach
the process because pi-commands.zsh sources pi-commands/litellm.env inside the
`pi-*` dispatch subshell — never into the interactive shell. The virtual key is
never placed on argv; Pi resolves it from `"apiKey": "$LITELLM_VIRTUAL_KEY"` in
~/.pi/agent/models.json. claude_runner.py must not import anything from here.
"""

from __future__ import annotations

import argparse
import os
import shlex
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from workflow.plan_store import write_meta
from workflow.prompt_render import render_system_prompt
from workflow.runner_common import (
    REVIEW_USER_PROMPT,
    TRUTHY,
    WORKFLOW_USER_PROMPT,
    after_plan,
    build_parser,
    emit,
    handoff_ticket,
    patch_log,
    plan_prompt_values,
    plan_user_prompt,
    read_user_prompts,
    resolve_plan_request,
    review_plan_path,
    review_prompt_values,
    run_interactive,
    run_streamed,
    spawn_handoff,
    write_prompt_values,
    write_user_prompt,
)
from workflow.runner_common import run_status as _run_status

HARNESS = "pi"
THINKING_LEVELS = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
PHASE_THINKING_DEFAULTS = {"plan": "high", "write": "medium", "review": "high"}
# The provider is a constant, not a setting: pi-commands exists to run Pi through
# the LiteLLM gateway and nothing else. A PI_PROVIDER variable in the environment
# is ignored.
PROVIDER = "litellm"
# Pi has no sandbox of its own, so review runs with the read-only allowlist Pi
# documents (`pi --tools read,grep,find,ls`). `bash` is excluded on purpose: it can
# write files. The price is that `git`/`gh` are unavailable during pi-review, which
# the review template is told about through {{reviewEvidence}}.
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


def commands_home() -> Path:
    configured = os.environ.get("PI_COMMANDS_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "pi-commands")


def use_stream_mode() -> bool:
    forced = os.environ.get("PI_COMMANDS_FORCE_STREAM", "").lower()
    return forced in TRUTHY or not sys.stdout.isatty()


# --- LiteLLM configuration ------------------------------------------------------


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


def require_litellm_config(phase: str) -> None:
    """Fail before any side effect (meta.json, logs, prompts) when config is missing.

    The URL is only consumed by models.json, and the key only by Pi's env
    interpolation, but both must exist for the run to be able to succeed.
    """
    litellm_base_url()
    litellm_virtual_key()
    phase_model(phase)
    phase_thinking(phase)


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
    # No --api-key: the secret would show in `ps`. Pi reads it from models.json's
    # `"apiKey": "$LITELLM_VIRTUAL_KEY"` using the environment we hand the child.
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
        argv.extend(["--tools", tools])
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


def pi_environment() -> dict[str, str]:
    # Defense in depth: pi-commands.zsh scopes litellm.env to this child, but a
    # user may still have CLAUDE_*/ANTHROPIC_* exported by hand. Strip them so they
    # cannot influence Pi. claude_environment() does the reverse for LITELLM_*/PI_*.
    return {
        k: v for k, v in os.environ.items() if not k.startswith(PI_CHILD_STRIPPED_PREFIXES)
    }


def debug_argv(command: list[str]) -> None:
    if os.environ.get("PI_COMMANDS_DEBUG", "").lower() not in TRUTHY:
        return
    parts = [
        f"<system-prompt:{len(arg)}-chars>"
        if index and command[index - 1] == "--append-system-prompt"
        else arg
        for index, arg in enumerate(command)
    ]
    print("-> argv: " + " ".join(shlex.quote(part) for part in parts), file=sys.stderr)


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
    phase: str,
    log_path: Path | None = None,
    tools: str | None = None,
    user_prompt: str = WORKFLOW_USER_PROMPT,
) -> int:
    require_litellm_config(phase)
    model = phase_model(phase)
    thinking = phase_thinking(phase)
    stream = use_stream_mode()
    command = build_pi_argv(
        binary=os.environ.get("PI_BIN", "pi"),
        model=model,
        thinking=thinking,
        system_prompt=prompt,
        user_prompt=user_prompt,
        tools=tools,
        stream=stream,
    )
    debug_argv(command)
    env = pi_environment()
    if not stream:
        print(f"-> Interactive Pi ({PROVIDER}/{model}, thinking={thinking})")
        return run_interactive(command, env, harness="Pi")
    return run_streamed(
        command,
        env,
        harness=HARNESS,
        log_path=log_path,
        render_event=render_stream_event,
    )


def patch_log_command(plan_path: str) -> str:
    return shlex.join(
        [
            "python3",
            str(commands_home() / "pi_runner.py"),
            "patch-log",
            "--plan",
            plan_path,
            "--json",
            '{"step":"status"}',
        ]
    )


def command_log_path(kind: str, directory: str | Path | None = None) -> Path:
    root = Path(directory) if directory else commands_home() / "logs"
    return root / f"{HARNESS}-{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.log"


# --- commands -------------------------------------------------------------------


def run_plan(args: argparse.Namespace) -> int:
    # First, before the plan store is consulted: every path through this function
    # needs the gateway (a fresh plan runs Pi, an approved plan hands off to
    # pi-write, --replan unlinks .approved). A missing setting therefore fails
    # here, naming the variable, before any side effect or spawned terminal.
    require_litellm_config("plan")
    request = resolve_plan_request(args)
    ticket = request.ticket
    approved = request.approved
    if approved.exists() and not args.replan:
        print(f"-> Approved plan already exists: {request.paths['planPath']}")
        return run_handoff_for(ticket) if not args.no_handoff else 0
    if args.replan:
        approved.unlink(missing_ok=True)
    write_meta(ticket)
    prompt = render_system_prompt(
        "plan", plan_prompt_values(request, handoff_command=f"pi-handoff {ticket}")
    )
    code = run_pi(
        prompt=prompt,
        phase="plan",
        log_path=command_log_path("plan", request.plan_dir),
        user_prompt=plan_user_prompt(ticket),
    )
    return after_plan(
        code,
        approved,
        no_handoff=args.no_handoff,
        handoff=lambda: run_handoff_for(ticket),
    )


def run_write(args: argparse.Namespace) -> int:
    require_litellm_config("write")
    prompts = read_user_prompts(args)
    values, ticket = write_prompt_values(
        getattr(args, "plan", None), prompts, patch_log_command=patch_log_command
    )
    return run_pi(
        prompt=render_system_prompt("write", values),
        phase="write",
        log_path=command_log_path("write", values["planDir"] or None),
        user_prompt=write_user_prompt(ticket),
    )


def run_review(args: argparse.Namespace) -> int:
    require_litellm_config("review")
    prompts = read_user_prompts(args)
    plan_path = review_plan_path(args)
    prompt = render_system_prompt(
        "review", review_prompt_values(prompts, plan_path, review_evidence=REVIEW_EVIDENCE)
    )
    return run_pi(
        prompt=prompt,
        phase="review",
        log_path=command_log_path("review", Path(plan_path).parent if plan_path else None),
        tools=REVIEW_TOOLS,
        user_prompt=REVIEW_USER_PROMPT,
    )


def run_handoff_for(ticket: str) -> int:
    """Pinned: an approved plan under pi-commands always hands off to pi-write.

    The spawned Orca terminal sources litellm.env through pi-commands.zsh and runs
    pi-write, so the *write* phase settings are what it needs. They are checked
    here, in the terminal the user is looking at, so a missing PI_WRITE_MODEL is
    reported by name before any terminal is opened.
    """
    require_litellm_config("write")
    return spawn_handoff(ticket, write_command="pi-write")


def run_handoff(args: argparse.Namespace) -> int:
    return run_handoff_for(handoff_ticket(args))


def run_status(args: argparse.Namespace) -> int:
    return _run_status(args, log_glob=f"{HARNESS}-*.log")


def parser() -> argparse.ArgumentParser:
    return build_parser(
        "pi-commands",
        {
            "plan": run_plan,
            "write": run_write,
            "review": run_review,
            "handoff": run_handoff,
            "status": run_status,
            "patch-log": patch_log,
        },
    )


def main() -> int:
    args = parser().parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
