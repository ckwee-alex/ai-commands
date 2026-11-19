#!/usr/bin/env python3.15
"""Claude Code CLI, session settings, and stream event rendering."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, TextIO

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from workflow.plan_workflow import (
    PhaseInvocation,
    patch_log,
    plan_phase,
    status,
    validate_ticket,
    write_phase,
)
from workflow.plan_store import plan_paths
from workflow.prompt_render import load_system_prompt
from workflow.process_io import (
    TRUTHY,
    debug_argv,
    emit,
    emit_stderr,
    run_interactive,
    run_streamed,
    stream_mode,
)

HARNESS_LABEL = "Claude Code"
# Claude Code accepts `auto` or 100k-1M. The 100k floor compacts so aggressively that a
# session thrashes after its first file read, blocking input for minutes at a time.
AUTOCOMPACT_DEFAULT = "auto"
AUTOCOMPACT_MIN_TOKENS = 100_000
AUTOCOMPACT_MAX_TOKENS = 1_000_000
PERMISSION_MODES = {
    "acceptEdits",
    "auto",
    "bypassPermissions",
    "dontAsk",
    "manual",
    "plan",
}
# `auto` routes each call through the safety classifier, so research Bash commands stop
# prompting while deny rules still apply. `acceptEdits` covers edits but not Bash, which
# stalls a planning run on things like `find -exec`.
PERMISSION_MODE_DEFAULT = "auto"
MODEL_DEFAULTS = {"plan": "claude-opus-5-5", "write": "claude-sonnet-5-5"}
EFFORT_DEFAULTS = {"plan": "high", "write": "medium"}
DELEGATE_ADVISOR_DEFAULT = "opus"
DELEGATE_MODEL_DEFAULT = "claude-sonnet-5-5"
DELEGATE_EFFORT_DEFAULT = "medium"
DELEGATE_AGENT_NAME = "implementer"
DELEGATE_AGENT_PROMPT = (
    "You implement an approved plan. Follow the plan and the repository conventions. "
    "Call the advisor tool before you select an approach, when you need help, and before "
    "you report the result. If the tool is unavailable, say so in your report. Report the "
    "files you changed and the test results."
)


def commands_home() -> Path:
    configured = os.environ.get("CLAUDE_COMMANDS_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "claude-commands")


def use_stream_mode() -> bool:
    return stream_mode(os.environ.get("CLAUDE_COMMANDS_FORCE_STREAM", ""))


# --- session knobs -------------------------------------------------------------


def validate_autocompact(value: str) -> str:
    normalized = value.strip().lower()
    if normalized == "auto":
        return normalized
    match = re.fullmatch(r"(\d+)([km])", normalized)
    if match:
        scale = 1_000 if match.group(2) == "k" else 1_000_000
        tokens = int(match.group(1)) * scale
        if AUTOCOMPACT_MIN_TOKENS <= tokens <= AUTOCOMPACT_MAX_TOKENS:
            return normalized
    raise SystemExit(
        f"Invalid autocompact window {value!r}. Use 'auto', or a size from "
        "100k to 1m, matching `claude --autocompact`."
    )


def permission_mode() -> str:
    value = os.environ.get("CLAUDE_PERMISSION_MODE", "").strip() or PERMISSION_MODE_DEFAULT
    if value not in PERMISSION_MODES:
        raise SystemExit(
            f"Invalid permission mode {value!r}. Choose one of: "
            f"{', '.join(sorted(PERMISSION_MODES))}."
        )
    return value


def autocompact_window() -> str:
    override = os.environ.get("CLAUDE_AUTOCOMPACT", "").strip()
    return validate_autocompact(override or AUTOCOMPACT_DEFAULT)


# --- argv and environment -------------------------------------------------------


def claude_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LITELLM_", "PI_"))}
    env.setdefault("ENABLE_TOOL_SEARCH", "auto:5")
    # Agent Teams stay off in every phase. The flag is pinned (not merely left
    # unset) so a shell export cannot switch teams on: the shared plan template
    # carries no teammate guardrails.
    env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "0"
    return env


def build_claude_argv(
    *,
    binary: str,
    model: str,
    effort: str,
    permission_mode: str,
    system_prompt: str,
    user_prompt: str,
    autocompact: str,
    additional_dirs: list[str] | None = None,
    stream: bool = False,
    advisor: str | None = None,
    agents: dict[str, Any] | None = None,
) -> list[str]:
    argv = [
        binary,
        "--model",
        model,
        "--effort",
        effort,
        "--permission-mode",
        permission_mode,
        "--autocompact",
        autocompact,
    ]
    if advisor:
        argv.extend(["--advisor", advisor])
    if agents:
        argv.extend(["--agents", json.dumps(agents)])
    for directory in additional_dirs or []:
        argv.extend(["--add-dir", directory])
    if stream:
        argv.extend(
            ["--print", "--output-format", "stream-json", "--include-partial-messages"]
        )
    # --add-dir is variadic, so it swallows any bare argument that follows it. The
    # positional prompt must stay behind a single-value flag or Claude Code starts
    # with an empty input box.
    argv.extend(["--append-system-prompt", system_prompt, user_prompt])
    return argv


# --- stream events ----------------------------------------------------------------


def render_stream_event(
    event: dict[str, Any],
    state: dict[str, bool],
    log: TextIO | None,
) -> None:
    event_type = event.get("type")
    if event_type == "system" and event.get("subtype") == "init":
        emit(f"-> Claude started ({event.get('model', 'unknown')})", log)
        return
    if event_type == "stream_event":
        inner = event.get("event") or {}
        if inner.get("type") == "content_block_start":
            block = inner.get("content_block") or {}
            if block.get("type") == "tool_use":
                emit(f"\n-> Tool: {block.get('name', 'unknown')}", log)
        elif inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta":
                emit(delta.get("text", ""), log, end="")
                state["text_streamed"] = True
        return
    if event_type == "result":
        result = event.get("result")
        failed = event.get("is_error")
        if failed:
            errors = event.get("errors") or []
            reason = "\n".join(errors) or result or event.get("subtype") or "unknown error"
            emit_stderr(f"Claude failed: {reason}", log)
        elif result and not state.get("text_streamed"):
            emit(str(result), log)
        cost = event.get("total_cost_usd")
        usage = event.get("usage") or {}
        details = []
        if cost is not None:
            details.append(f"${cost:.4f}")
        if usage.get("input_tokens") is not None:
            details.append(f"in={usage['input_tokens']}")
        if usage.get("output_tokens") is not None:
            details.append(f"out={usage['output_tokens']}")
        suffix = f" ({', '.join(details)})" if details else ""
        outcome = "failed" if failed else "finished"
        emit(f"\n-> Claude {outcome}{suffix}", log)


# --- running Claude Code -------------------------------------------------------


def run_claude(
    *,
    prompt: str,
    model: str,
    effort: str,
    permission_mode: str,
    user_prompt: str,
    log_path: Path | None = None,
    additional_dirs: list[str] | None = None,
    advisor: str | None = None,
    agents: dict[str, Any] | None = None,
    planning_ticket: str | None = None,
) -> int:
    stream = use_stream_mode()
    command = build_claude_argv(
        binary=os.environ.get("CLAUDE_BIN", "claude"),
        model=model,
        effort=effort,
        permission_mode=permission_mode,
        system_prompt=prompt,
        user_prompt=user_prompt,
        autocompact=autocompact_window(),
        additional_dirs=additional_dirs,
        stream=stream,
        advisor=advisor,
        agents=agents,
    )
    debug_argv(command, enabled=os.environ.get("CLAUDE_COMMANDS_DEBUG", "").lower() in TRUTHY)
    env = claude_environment()
    if planning_ticket:
        env["AI_COMMANDS_PLAN_TICKET"] = planning_ticket
    if not stream:
        print(f"-> Interactive Claude Code ({model}, effort={effort}, mode={permission_mode})")
        return run_interactive(command, env, harness_label=HARNESS_LABEL)
    return run_streamed(
        command,
        env,
        harness_label=HARNESS_LABEL,
        log_path=log_path,
        render_event=render_stream_event,
    )


def delegate_agents(write_prompt: str) -> dict[str, Any]:
    return {
        DELEGATE_AGENT_NAME: {
            "description": "Implements an approved plan. Use for all code changes.",
            "prompt": f"{write_prompt}\n\n{DELEGATE_AGENT_PROMPT}",
            "model": os.environ.get("CLAUDE_DELEGATE_MODEL", DELEGATE_MODEL_DEFAULT),
            "effort": os.environ.get("CLAUDE_DELEGATE_EFFORT", DELEGATE_EFFORT_DEFAULT),
        }
    }


def _run_phase(invocation: PhaseInvocation) -> int:
    phase = invocation.phase.upper()
    system_prompt = invocation.system_prompt
    advisor = None
    agents = None
    if invocation.phase == "write" and invocation.plan_dir is not None:
        system_prompt = load_system_prompt("delegate")
        advisor = os.environ.get("CLAUDE_DELEGATE_ADVISOR", DELEGATE_ADVISOR_DEFAULT)
        agents = delegate_agents(invocation.system_prompt)
    return run_claude(
        prompt=system_prompt,
        model=os.environ.get(f"CLAUDE_{phase}_MODEL", MODEL_DEFAULTS[invocation.phase]),
        effort=os.environ.get(f"CLAUDE_{phase}_EFFORT", EFFORT_DEFAULTS[invocation.phase]),
        permission_mode=permission_mode(),
        log_path=invocation.log_path,
        additional_dirs=[str(invocation.plan_dir)] if invocation.plan_dir else None,
        user_prompt=invocation.user_prompt,
        advisor=advisor,
        agents=agents,
        planning_ticket=invocation.planning_ticket,
    )


# --- commands -------------------------------------------------------------------


def run_plan(args: argparse.Namespace) -> int:
    return plan_phase(args, runner_script=Path(__file__).absolute(), run_phase=_run_phase)


def run_write(args: argparse.Namespace) -> int:
    return write_phase(args, commands_home=commands_home(), run_phase=_run_phase)


def run_delegate(args: argparse.Namespace) -> int:
    ticket = validate_ticket(args.ticket)
    args.plan = str(plan_paths(ticket).plan)
    return write_phase(args, commands_home=commands_home(), run_phase=_run_phase, expected_ticket=ticket)


def _add_prompt_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--prompt-file", metavar="PATH", help="read prompt text from a file")
    command.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        metavar="TEXT",
        help="prompt text; repeatable. Use --prompt=-text when it begins with a dash",
    )
    command.add_argument("prompts", nargs="*", help="prompt text")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="claude-commands")
    commands = root.add_subparsers(dest="command", required=True)

    plan = commands.add_parser(
        "plan",
        prog="claude-plan",
        description="Research and write plan.md + plan.html for a ticket, then hand off once approved.",
        epilog=(
            "Defaults: Opus 5.5, high effort, auto permission. Override with CLAUDE_PLAN_MODEL,\n"
            "CLAUDE_PLAN_EFFORT, CLAUDE_PERMISSION_MODE, CLAUDE_AUTOCOMPACT (claude-commands/README.md)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    plan.add_argument(
        "--ticket",
        metavar="TICKET",
        help="Jira ticket ID (e.g. LOAN-12345); inferred from a Jira URL, the prompt, or the branch",
    )
    _add_prompt_arguments(plan)
    plan.add_argument("--no-handoff", action="store_true", help="plan only; never start the writer")
    plan.add_argument("--replan", action="store_true", help="clear the approval marker and plan again")
    plan.set_defaults(run=run_plan)

    write = commands.add_parser(
        "write",
        prog="claude-write",
        description="Implement a request or an approved plan.",
        epilog="Defaults: Sonnet 5.5, medium effort, auto permission (CLAUDE_WRITE_MODEL / CLAUDE_WRITE_EFFORT).",
    )
    write.add_argument("--plan", metavar="PATH", help="approved plan.md to give to an implementer subagent")
    _add_prompt_arguments(write)
    write.set_defaults(run=run_write)

    delegate = commands.add_parser(
        "delegate",
        prog="claude-delegate",
        description="Give the ticket's approved plan to an implementer subagent.",
    )
    delegate.add_argument("ticket", help="ticket ID")
    delegate.add_argument("prompts", nargs=argparse.REMAINDER, help="prompt text")
    delegate.set_defaults(run=run_delegate)

    plan_status = commands.add_parser(
        "status",
        prog="claude-plan-status",
        description="Show plan artifacts and stream-mode logs for a ticket.",
    )
    plan_status.add_argument("ticket")
    plan_status.add_argument("--json", action="store_true", help="machine-readable output")
    plan_status.set_defaults(run=status)

    patch = commands.add_parser(
        "patch-log",
        prog="claude_runner.py patch-log",
        description="Merge keys into plans/<TICKET>/implementation-log.json.",
    )
    patch.add_argument("--plan", required=True, metavar="PATH")
    patch.add_argument("--json", required=True, metavar="OBJECT")
    patch.set_defaults(run=patch_log)
    return root


def main() -> int:
    args = parser().parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
