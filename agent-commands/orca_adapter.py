#!/usr/bin/env python3
"""Orca adapter for agent-commands — spawn agent-write in a new Orca terminal."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ORCA_BIN = os.environ.get("ORCA_BIN") or "orca"
# Callers treat this as "skip the handoff", not as a failure. Keep in sync with
# agent-commands.zsh.
EXIT_ORCA_DOWN = 3


def run_orca(args: list[str]) -> dict:
    proc = subprocess.run(
        [ORCA_BIN, *args, "--json"],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ.copy(),
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "orca command failed"
        raise SystemExit(detail)
    return json.loads(proc.stdout)


def spawn_write(
    *,
    ticket: str,
    plan: str,
    runner: str = "agent",
    worktree: str = "active",
) -> tuple[int, dict[str, str] | str]:
    """Spawn the selected write adapter in Orca.

    Returns (exit_code, payload_or_error_message).
    exit_code EXIT_ORCA_DOWN means Orca is unavailable — not a hard failure.
    """
    plan_path = str(Path(plan).resolve())
    if not Path(plan_path).is_file():
        raise SystemExit(f"plan not found: {plan_path}")
    if runner not in {"agent", "claude"}:
        raise SystemExit(f"unknown write runner: {runner}")
    write_command = f"{runner}-write"

    if subprocess.run([ORCA_BIN, "status", "--json"], capture_output=True).returncode != 0:
        return EXIT_ORCA_DOWN, "Orca is not running"

    create = run_orca(
        [
            "terminal",
            "create",
            "--worktree",
            worktree,
            "--title",
            f"{write_command}: {ticket}",
        ]
    )
    handle = (create.get("result") or {}).get("terminal", {}).get("handle", "")
    if not handle:
        raise SystemExit("could not parse orca terminal handle")

    send = subprocess.run(
        [
            ORCA_BIN,
            "terminal",
            "send",
            "--terminal",
            handle,
            "--text",
            f"{write_command} --plan '{plan_path}'",
            "--enter",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if send.returncode != 0:
        detail = send.stderr.strip() or send.stdout.strip() or "orca terminal send failed"
        raise SystemExit(detail)

    return 0, {"ok": True, "terminalHandle": handle, "planPath": plan_path}


def cmd_spawn_write(args: argparse.Namespace) -> int:
    code, result = spawn_write(
        ticket=args.ticket,
        plan=args.plan,
        runner=args.runner,
        worktree=args.worktree,
    )
    if code == EXIT_ORCA_DOWN:
        print(result, file=sys.stderr)
        return EXIT_ORCA_DOWN
    if args.quiet:
        print(result["terminalHandle"])
    else:
        print(json.dumps(result, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Orca adapter for agent-commands")
    sub = parser.add_subparsers(dest="command", required=True)

    spawn = sub.add_parser("spawn-write", help="spawn agent-write in a new Orca terminal")
    spawn.add_argument("--ticket", required=True)
    spawn.add_argument("--plan", required=True)
    spawn.add_argument("--runner", choices=("agent", "claude"), default="agent")
    spawn.add_argument("--worktree", default="active")
    spawn.add_argument("--quiet", action="store_true", help="print terminal handle only")
    spawn.set_defaults(func=cmd_spawn_write)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
