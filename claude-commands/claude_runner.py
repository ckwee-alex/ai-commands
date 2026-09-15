#!/usr/bin/env python3
"""Claude Code workflow commands with persistent plans and Orca handoff.

This module owns only what differs from pi_runner.py: Claude Code session knobs
(model, effort, permission mode, autocompact), the `claude` argv, the
child environment, and the stream-json event renderer. Everything harness-neutral
lives in workflow/runner_common.py.

Credential boundary: this module reads only CLAUDE_* variables and never a
LITELLM_*/PI_* one. pi_runner.py must not import anything from here.
"""

from __future__ import annotations

import argparse
import os
import re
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

HARNESS = "claude"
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
# stalls a planning run on things like `find -exec`. Review stays read-only.
PERMISSION_MODE_DEFAULTS = {"plan": "auto", "write": "auto", "review": "plan"}
# Claude Code's `plan` permission mode still allows read-only Bash, so the review
# can inspect the real diff.
REVIEW_EVIDENCE = (
    "Invoke `/code-review`. Inspect `gh stack view`, the complete relevant diff, the "
    "approved plan when supplied, and repository conventions."
)


def commands_home() -> Path:
    configured = os.environ.get("CLAUDE_COMMANDS_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "claude-commands")


def use_stream_mode() -> bool:
    forced = os.environ.get("CLAUDE_COMMANDS_FORCE_STREAM", "").lower()
    return forced in TRUTHY or not sys.stdout.isatty()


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


def permission_mode(command: str) -> str:
    value = (
        os.environ.get("CLAUDE_PERMISSION_MODE", "").strip()
        or PERMISSION_MODE_DEFAULTS[command]
    )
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
    # Defense in depth: pi-commands.zsh scopes litellm.env to its own child, but a
    # user may still have LITELLM_*/PI_* exported by hand. Drop them so the Claude
    # child never inherits the LiteLLM gateway URL or virtual key.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("LITELLM_") and not key.startswith("PI_")
    }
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


def debug_argv(command: list[str]) -> None:
    if os.environ.get("CLAUDE_COMMANDS_DEBUG", "").lower() not in TRUTHY:
        return
    parts = [
        f"<system-prompt:{len(arg)}-chars>"
        if index and command[index - 1] == "--append-system-prompt"
        else arg
        for index, arg in enumerate(command)
    ]
    print("-> argv: " + " ".join(shlex.quote(part) for part in parts), file=sys.stderr)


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
        if result and not event.get("is_error") and not state.get("text_streamed"):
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
        emit(f"\n-> Claude finished{suffix}", log)


# --- running Claude Code -------------------------------------------------------


def run_claude(
    *,
    prompt: str,
    model: str,
    effort: str,
    permission_mode: str,
    log_path: Path | None = None,
    additional_dirs: list[str] | None = None,
    user_prompt: str = WORKFLOW_USER_PROMPT,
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
    )
    debug_argv(command)
    env = claude_environment()
    if not stream:
        print(f"-> Interactive Claude Code ({model}, effort={effort}, mode={permission_mode})")
        return run_interactive(command, env, harness="Claude Code")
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
            str(commands_home() / "claude_runner.py"),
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
        "plan", plan_prompt_values(request, handoff_command=f"claude-handoff {ticket}")
    )
    code = run_claude(
        prompt=prompt,
        model=os.environ.get("CLAUDE_PLAN_MODEL", "sonnet"),
        effort=os.environ.get("CLAUDE_PLAN_EFFORT", "high"),
        permission_mode=permission_mode("plan"),
        log_path=command_log_path("plan", request.plan_dir),
        additional_dirs=[request.plan_dir],
        user_prompt=plan_user_prompt(ticket),
    )
    return after_plan(
        code,
        approved,
        no_handoff=args.no_handoff,
        handoff=lambda: run_handoff_for(ticket),
    )


def run_write(args: argparse.Namespace) -> int:
    prompts = read_user_prompts(args)
    values, ticket = write_prompt_values(
        getattr(args, "plan", None), prompts, patch_log_command=patch_log_command
    )
    return run_claude(
        prompt=render_system_prompt("write", values),
        model=os.environ.get("CLAUDE_WRITE_MODEL", "sonnet"),
        effort=os.environ.get("CLAUDE_WRITE_EFFORT", "medium"),
        permission_mode=permission_mode("write"),
        log_path=command_log_path("write", values["planDir"] or None),
        additional_dirs=[values["planDir"]] if values["planDir"] else None,
        user_prompt=write_user_prompt(ticket),
    )


def run_review(args: argparse.Namespace) -> int:
    prompts = read_user_prompts(args)
    plan_path = review_plan_path(args)
    prompt = render_system_prompt(
        "review", review_prompt_values(prompts, plan_path, review_evidence=REVIEW_EVIDENCE)
    )
    return run_claude(
        prompt=prompt,
        model=os.environ.get("CLAUDE_REVIEW_MODEL", "opus"),
        effort=os.environ.get("CLAUDE_REVIEW_EFFORT", "high"),
        permission_mode=permission_mode("review"),
        log_path=command_log_path("review", Path(plan_path).parent if plan_path else None),
        additional_dirs=[str(Path(plan_path).parent)] if plan_path else None,
        user_prompt=REVIEW_USER_PROMPT,
    )


def run_handoff_for(ticket: str) -> int:
    """Pinned: an approved plan under claude-commands always hands off to claude-write."""
    return spawn_handoff(ticket, write_command="claude-write")


def run_handoff(args: argparse.Namespace) -> int:
    return run_handoff_for(handoff_ticket(args))


def run_status(args: argparse.Namespace) -> int:
    return _run_status(args, log_glob=f"{HARNESS}-*.log")


def parser() -> argparse.ArgumentParser:
    return build_parser(
        "claude-commands",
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
