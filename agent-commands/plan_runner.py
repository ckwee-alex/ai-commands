#!/usr/bin/env python3
"""Run agent-plan end-to-end — deep module behind thin zsh dispatch."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from cli_parse import parse_command
from cursor_dispatch import run_cursor_agent, use_stream_mode
from handoff_runner import run_handoff
from plan_lifecycle import post_plan, start_plan
from plan_store import is_valid_ticket, resolve_plan_inputs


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

    agent_argv = ["--plan", "--model", "gpt-5.6-sol-max", start["prompt"], *inputs.prompts]
    plan_exit = run_cursor_agent(agent_argv)
    if plan_exit != 0:
        return plan_exit

    post = post_plan(ticket, auto_handoff=auto_handoff)
    print_messages(post)
    if post.get("shouldHandoff"):
        os.environ["AGENT_COMMANDS_QUIET"] = "1"
        return run_handoff([ticket], quiet=True)
    return 0


def main() -> int:
    return run_plan(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
