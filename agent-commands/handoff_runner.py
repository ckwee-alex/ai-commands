#!/usr/bin/env python3
"""Run agent-handoff — validate plan and spawn implementation in Orca."""

from __future__ import annotations

import sys

from cli_parse import parse_command
from orca_adapter import EXIT_ORCA_DOWN, spawn_write
from plan_lifecycle import validate_handoff
from plan_store import is_valid_ticket, resolve_ticket


def print_messages(payload: dict) -> None:
    for message in payload.get("messages", []):
        print(message)


def run_handoff(argv: list[str], *, quiet: bool = False) -> int:
    parsed = parse_command("handoff", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    ticket = (parsed.get("options") or {}).get("ticket", "").strip()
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

    code, result = spawn_write(ticket=ticket, plan=plan_path)
    if code == EXIT_ORCA_DOWN:
        print(f"-> {result}; skipping automatic handoff.", file=sys.stderr)
        print(f"   Run manually: agent-write --plan '{plan_path}'", file=sys.stderr)
        return 0
    if not quiet:
        handle = result["terminalHandle"]
        print(f"-> Handoff sent to Orca terminal {handle}")
    return 0


def main() -> int:
    return run_handoff(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
