#!/usr/bin/env python3
"""Unified entry point for agent-plan, agent-write, agent-review, agent-handoff, and agent-plan-status."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from cli_parse import parse_command
from cursor_dispatch import run_cursor_agent, use_stream_mode
from orca_adapter import EXIT_ORCA_DOWN, spawn_write
from plan_lifecycle import post_plan, start_plan, validate_handoff
from plan_status import run_status
from plan_store import is_valid_ticket, resolve_plan_inputs, resolve_ticket
from prompt_render import render_review_prompt, render_write_prompt

COMMANDS = frozenset({"plan", "write", "review", "handoff", "status"})


def print_messages(payload: dict) -> None:
    for message in payload.get("messages", []):
        print(message)


def read_stdin() -> str | None:
    if sys.stdin.isatty():
        return None
    text = sys.stdin.read()
    return text if text.strip() else None


def run_plan(argv: list[str]) -> int:
    parsed = parse_command("plan", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    options = parsed.get("options") or {}
    try:
        inputs = resolve_plan_inputs(
            explicit_ticket=options.get("ticket") or None,
            positional=list(parsed.get("prompts") or []),
            prompt_file=options.get("promptFile") or None,
            stdin_text=read_stdin(),
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    ticket = inputs.ticket
    if not ticket and sys.stdin.isatty():
        ticket = input("Enter ticket ID (e.g., LOAN-12345): ").strip()
    if not ticket:
        print(
            "Error: A ticket ID is required to generate the plan structure.",
            file=sys.stderr,
        )
        return 1
    if not is_valid_ticket(ticket):
        print(
            f"Error: '{ticket}' is not a valid ticket id (expected LOAN-12345).",
            file=sys.stderr,
        )
        print(
            "   Use --ticket LOAN-12345 or include a Jira browse URL in the prompt.",
            file=sys.stderr,
        )
        return 1

    if inputs.ticket_inferred:
        print(f"-> Resolved ticket ID: {ticket}")

    auto_handoff = not options.get("noHandoff")
    replan = bool(options.get("replan"))

    start = start_plan(ticket, replan=replan)
    print_messages(start)

    if start.get("alreadyApproved"):
        if auto_handoff:
            if not os.environ.get("AGENT_COMMANDS_QUIET"):
                print(
                    "hint: agent-handoff [TICKET]  ·  agent-handoff --help",
                    file=sys.stderr,
                )
            return run_handoff([ticket], quiet=False)
        print(
            f"   Run agent-handoff {ticket} to spawn implementation, "
            f"or agent-plan --replan {ticket} to plan again."
        )
        return 0

    plan_dir = start["context"]["planDir"]
    Path(plan_dir).mkdir(parents=True, exist_ok=True)
    if use_stream_mode():
        log_path = f"{plan_dir}/agent-run-{datetime.now():%Y%m%d-%H%M%S}.log"
        os.environ["AGENT_COMMANDS_STREAM_LOG"] = log_path
        print(f"-> Full output log: {log_path}")
        print("-> Starting cursor-agent (stream mode)...")
    else:
        os.environ.pop("AGENT_COMMANDS_STREAM_LOG", None)
        print("-> Starting cursor-agent (interactive mode)...")

    agent_argv = ["--plan", "--model", "auto-smart[optimize_for=intelligence]", start["prompt"], *inputs.prompts]
    plan_exit = run_cursor_agent(agent_argv)
    if plan_exit != 0:
        return plan_exit

    post = post_plan(ticket, auto_handoff=auto_handoff)
    print_messages(post)
    if post.get("shouldHandoff"):
        os.environ["AGENT_COMMANDS_QUIET"] = "1"
        return run_handoff([ticket], quiet=True)
    return 0


def run_write(argv: list[str]) -> int:
    parsed = parse_command("write", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    plan_path = (parsed.get("options") or {}).get("plan", "").strip()
    prompts = list(parsed.get("prompts") or [])
    if plan_path:
        plan_path = str(Path(plan_path).resolve())

    content = render_write_prompt(plan_path=plan_path or None)
    args = list(prompts)
    if plan_path and not args:
        args = [f"Implement the specifications in {plan_path}"]

    return run_cursor_agent(["--model", "auto-smart[optimize_for=cost]", content, *args])


def run_review(argv: list[str]) -> int:
    parsed = parse_command("review", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    options = parsed.get("options") or {}
    plan_path = options.get("plan", "").strip()
    if plan_path:
        plan_path = str(Path(plan_path).resolve())
        if not Path(plan_path).is_file():
            print(f"Error: Plan not found: {plan_path}", file=sys.stderr)
            return 1
    prompts = list(parsed.get("prompts") or [])
    content = render_review_prompt(plan_path=plan_path or None)
    return run_cursor_agent(["--model", "auto-smart[optimize_for=balance]", content, *prompts])


def run_handoff(argv: list[str], *, quiet: bool = False) -> int:
    parsed = parse_command("handoff", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    ticket = (parsed.get("options") or {}).get("ticket", "").strip()
    runner = (parsed.get("options") or {}).get("runner", "agent")
    if not ticket:
        ticket = resolve_ticket(None, [])
    if not ticket and sys.stdin.isatty():
        ticket = input("Enter ticket ID (e.g., LOAN-12345): ").strip()
    if not ticket:
        print("Error: A ticket ID is required.", file=sys.stderr)
        return 1
    if not is_valid_ticket(ticket):
        print(f"Error: '{ticket}' is not a valid ticket id.", file=sys.stderr)
        return 1

    check = validate_handoff(ticket)
    if not quiet:
        print_messages(check)

    plan_path = check["context"]["planPath"]
    if not quiet:
        print("-> Spawning implementation agent in a new Orca terminal...")

    worktree = f"path:{check['context']['repoRoot']}"
    code, result = spawn_write(
        ticket=ticket,
        plan=plan_path,
        runner=runner,
        worktree=worktree,
    )
    if code == EXIT_ORCA_DOWN:
        print(f"-> {result}; skipping automatic handoff.", file=sys.stderr)
        print(f"   Run manually: {runner}-write --plan '{plan_path}'", file=sys.stderr)
        return 0
    if not quiet:
        handle = result["terminalHandle"]
        print(f"-> Handoff sent to Orca terminal {handle}")
    return 0


RUNNERS = {
    "plan": run_plan,
    "write": run_write,
    "review": run_review,
    "handoff": run_handoff,
    "status": run_status,
}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in {"-h", "--help"}:
        print(
            "usage: agent_runner.py <plan|write|review|handoff|status> [args...]",
            file=sys.stderr,
        )
        return 2

    command = sys.argv[1]
    if command not in COMMANDS:
        print(f"unknown command: {command}", file=sys.stderr)
        return 2

    return RUNNERS[command](sys.argv[2:])


if __name__ == "__main__":
    raise SystemExit(main())
