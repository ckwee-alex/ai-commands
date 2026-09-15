#!/usr/bin/env python3
"""Plan store helpers for agent-commands (paths, ticket resolution, meta.json)."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TICKET_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
TICKET_IN_TEXT_RE = re.compile(r"([A-Z][A-Z0-9]+-\d+)")


def commands_home() -> Path:
    legacy = os.environ.get("AGENT_PLAN_WRITE_HOME", "").strip()
    base = os.environ.get("AGENT_COMMANDS_HOME", "").strip() or legacy or str(
        Path.home() / "Documents" / "agent-commands"
    )
    return Path(base)


def plan_store_mode() -> str:
    return os.environ.get("AGENT_PLAN_STORE", "documents")


def plan_dir_for(ticket: str) -> Path:
    if plan_store_mode() == "repo":
        return Path("docs/plans") / ticket
    if plan_store_mode() != "documents":
        raise SystemExit(f"unknown AGENT_PLAN_STORE={plan_store_mode()!r}")
    return commands_home() / "plans" / ticket


def plan_context(ticket: str) -> dict:
    plan_dir = plan_dir_for(ticket)
    plan_md = (plan_dir / "plan.md").resolve()
    return {
        "ticketId": ticket,
        "planDir": str(plan_dir.resolve()),
        "planPath": str(plan_md),
        "planHtmlPath": str(plan_md.with_suffix(".html")),
        "approvedPath": str((plan_dir / ".approved").resolve()),
        "metaPath": str((plan_dir / "meta.json").resolve()),
        "repoRoot": str(Path.cwd().resolve()),
        "store": plan_store_mode(),
    }


def resolve_ticket(explicit: str | None, args: list[str]) -> str | None:
    if explicit and TICKET_RE.match(explicit):
        return explicit
    for arg in args:
        if TICKET_RE.match(arg):
            return arg
        m = TICKET_IN_TEXT_RE.search(arg)
        if m:
            return m.group(1)
    branch = subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip() or subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    m = TICKET_IN_TEXT_RE.search(branch or "")
    return m.group(1) if m else None


def write_meta(ticket: str) -> None:
    ctx = plan_context(ticket)
    path = Path(ctx["metaPath"])
    path.parent.mkdir(parents=True, exist_ok=True)
    branch = subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    payload = {
        "ticketId": ticket,
        "repoRoot": ctx["repoRoot"],
        "branch": branch,
        "store": ctx["store"],
        "updatedAt": time.time(),
    }
    if path.exists():
        try:
            payload = {**json.loads(path.read_text(encoding="utf-8")), **payload}
        except (json.JSONDecodeError, OSError):
            pass
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan store for agent-commands")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ctx = sub.add_parser("context", help="print plan paths json for a ticket")
    p_ctx.add_argument("ticket")
    p_ctx.set_defaults(
        func=lambda a: print(json.dumps(plan_context(a.ticket), indent=2)) or 0
    )

    p_res = sub.add_parser("resolve-ticket", help="resolve ticket from args")
    p_res.add_argument("--ticket", default="")
    p_res.add_argument("rest", nargs="*")
    p_res.set_defaults(
        func=lambda a: (
            print(t)
            if (t := resolve_ticket(a.ticket or None, a.rest))
            else sys.exit(1)
        )
        or 0
    )

    p_meta = sub.add_parser("write-meta", help="write meta.json for ticket")
    p_meta.add_argument("ticket")
    p_meta.set_defaults(func=lambda a: write_meta(a.ticket) or 0)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
