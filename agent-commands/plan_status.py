#!/usr/bin/env python3
"""Inspect agent-plan run state for a ticket."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from plan_lifecycle import PlanContext

BRIDGE = Path.home() / "Documents" / "orca-feedback-bridge" / "feedback_bridge.py"


def running_agents_for(ticket: str, ctx: PlanContext) -> list[dict]:
    proc = subprocess.run(
        ["ps", "ax", "-o", "pid=,stat=,command="],
        capture_output=True,
        text=True,
        check=False,
    )
    matches: list[dict] = []
    needles = {ticket, str(ctx.plan_path), str(ctx.plan_dir)}
    for line in proc.stdout.splitlines():
        if "cursor-agent" not in line:
            continue
        if not any(n in line for n in needles):
            continue
        line = line.strip()
        pid_str, rest = line.split(None, 1)
        stat, cmd = rest.split(None, 1)
        if not pid_str.isdigit():
            continue
        pid = int(pid_str)
        matches.append(
            {
                "pid": pid,
                "attached": "+" in stat,
                "commandPreview": cmd[:240] + ("..." if len(cmd) > 240 else ""),
            }
        )
    return matches


def bridge_sessions_for(ticket: str) -> list[dict]:
    if not BRIDGE.is_file():
        return []
    proc = subprocess.run(
        [sys.executable, str(BRIDGE), "sessions", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    sessions = json.loads(proc.stdout).get("sessions", [])
    label = f"agent-plan:{ticket}"
    return [s for s in sessions if s.get("label") == label]


def recent_logs(plan_dir: Path) -> list[str]:
    if not plan_dir.is_dir():
        return []
    return sorted(str(p) for p in plan_dir.glob("agent-run-*.log"))


def plan_status(ticket: str) -> dict:
    ctx = PlanContext.for_ticket(ticket)
    agents = running_agents_for(ticket, ctx)
    artifacts = {
        "planMd": ctx.plan_path.is_file(),
        "planHtml": ctx.plan_html_path.is_file(),
        "approved": ctx.approved_path.is_file(),
        "meta": ctx.meta_path.is_file(),
    }
    state = "not_started"
    if agents:
        state = "running"
    elif artifacts["approved"]:
        state = "approved"
    elif artifacts["planMd"]:
        state = "planned_not_approved"
    elif artifacts["meta"]:
        state = "started_no_plan"

    return {
        "ticketId": ticket,
        "state": state,
        "summary": _summary(state, agents, artifacts),
        "artifacts": {
            "planPath": str(ctx.plan_path),
            "planHtmlPath": str(ctx.plan_html_path),
            "approvedPath": str(ctx.approved_path),
            **artifacts,
        },
        "runningAgents": agents,
        "bridgeSessions": bridge_sessions_for(ticket),
        "runLogs": recent_logs(ctx.plan_dir),
        "repoRoot": str(ctx.repo_root),
    }


def _summary(state: str, agents: list[dict], artifacts: dict) -> str:
    if state == "running":
        attached = sum(1 for a in agents if a.get("attached"))
        orphaned = len(agents) - attached
        parts = [f"{len(agents)} cursor-agent process(es) still running"]
        if orphaned:
            parts.append(f"{orphaned} orphaned (terminal was likely closed)")
        if not artifacts.get("planMd"):
            parts.append("plan.md not written yet")
        return "; ".join(parts)
    if state == "approved":
        return "Plan approved — run agent-handoff to implement"
    if state == "planned_not_approved":
        return "Plan files exist but not approved — annotate plan.html or replan"
    if state == "started_no_plan":
        return "Planning was started but produced no plan.md — prior run likely aborted"
    return "No active run and no plan artifacts"


def run_status(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect agent-plan state for a ticket",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("ticket", nargs="?")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.help or not args.ticket:
        return 2

    payload = plan_status(args.ticket)
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Ticket: {payload['ticketId']}")
        print(f"State:  {payload['state']}")
        print(f"Summary: {payload['summary']}")
        print(f"Worktree: {payload['repoRoot']}")
        arts = payload["artifacts"]
        print("Artifacts:")
        print(f"  plan.md:   {'yes' if arts['planMd'] else 'no'}  ({arts['planPath']})")
        print(f"  plan.html: {'yes' if arts['planHtml'] else 'no'}")
        print(f"  .approved: {'yes' if arts['approved'] else 'no'}")
        if payload["runningAgents"]:
            print("Running agents:")
            for agent in payload["runningAgents"]:
                tag = "attached" if agent["attached"] else "orphaned"
                print(f"  pid {agent['pid']} ({tag})")
        if payload["bridgeSessions"]:
            print(f"Bridge sessions: {len(payload['bridgeSessions'])} registered")
        if payload["runLogs"]:
            print("Run logs:")
            for path in payload["runLogs"][-5:]:
                print(f"  {path}")
    return 0


def main() -> int:
    return run_status(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
