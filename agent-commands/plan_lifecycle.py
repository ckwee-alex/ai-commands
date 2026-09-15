#!/usr/bin/env python3
"""Plan lifecycle orchestration for agent-plan and agent-handoff."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from plan_store import (
    commands_home,
    plan_context,
    resolve_ticket,
    write_meta,
)
from prompt_render import render_template

DEFAULT_BRIDGE = Path.home() / "Documents" / "orca-feedback-bridge" / "feedback_bridge.py"
PLAN_FEEDBACK_PREFIX = "[Plan feedback]"


@dataclass(frozen=True)
class PlanContext:
    ticket_id: str
    plan_dir: Path
    plan_path: Path
    plan_html_path: Path
    approved_path: Path
    meta_path: Path
    repo_root: Path
    store: str
    commands_home: Path
    feedback_bridge: Path

    @classmethod
    def for_ticket(cls, ticket: str) -> PlanContext:
        raw = plan_context(ticket)
        bridge_env = os.environ.get("ORCA_FEEDBACK_BRIDGE", "").strip()
        bridge = Path(bridge_env) if bridge_env else DEFAULT_BRIDGE
        return cls(
            ticket_id=ticket,
            plan_dir=Path(raw["planDir"]),
            plan_path=Path(raw["planPath"]),
            plan_html_path=Path(raw["planHtmlPath"]),
            approved_path=Path(raw["approvedPath"]),
            meta_path=Path(raw["metaPath"]),
            repo_root=Path(raw["repoRoot"]),
            store=raw["store"],
            commands_home=commands_home(),
            feedback_bridge=bridge,
        )

    def has_plan(self) -> bool:
        return self.plan_path.is_file()

    def is_approved(self) -> bool:
        return self.approved_path.is_file()

    def to_dict(self) -> dict[str, str]:
        return {
            "ticketId": self.ticket_id,
            "planDir": str(self.plan_dir),
            "planPath": str(self.plan_path),
            "planHtmlPath": str(self.plan_html_path),
            "approvedPath": str(self.approved_path),
            "metaPath": str(self.meta_path),
            "repoRoot": str(self.repo_root),
            "store": self.store,
            "commandsHome": str(self.commands_home),
            "feedbackBridge": str(self.feedback_bridge),
        }


def prepare(ctx: PlanContext, *, replan: bool) -> list[str]:
    messages: list[str] = []
    ctx.plan_dir.mkdir(parents=True, exist_ok=True)
    write_meta(ctx.ticket_id)
    messages.append(f"-> Plan store ({ctx.store}): {ctx.plan_dir}")
    messages.append(f"-> Implementation worktree: {ctx.repo_root}")
    if replan and ctx.approved_path.exists():
        ctx.approved_path.unlink()
        messages.append(f"-> Replanning: cleared approval marker at {ctx.approved_path}")
    return messages


def register_bridge(ctx: PlanContext) -> tuple[str | None, list[str]]:
    messages: list[str] = []
    adapter = ctx.commands_home / "orca_adapter.py"
    if not ctx.feedback_bridge.is_file():
        messages.append(
            f"-> Warning: feedback bridge not found at {ctx.feedback_bridge}; "
            "HTML feedback disabled."
        )
        return None, messages
    if not adapter.is_file():
        messages.append(f"-> Warning: orca_adapter.py not found; HTML feedback disabled.")
        return None, messages

    proc = subprocess.run(
        [
            sys.executable,
            str(adapter),
            "bridge-register",
            "--worktree",
            str(ctx.repo_root),
            "--label",
            f"agent-plan:{ctx.ticket_id}",
            "--prefix",
            PLAN_FEEDBACK_PREFIX,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "bridge register failed"
        messages.append(f"-> Warning: feedback bridge register failed: {detail}")
        return None, messages

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        messages.append("-> Warning: could not parse feedback bridge sessionId.")
        return None, messages

    session_id = (payload.get("sessionId") or "").strip() or None
    if not session_id:
        messages.append("-> Warning: could not parse feedback bridge sessionId.")
        return None, messages

    terminal_handle = (payload.get("terminalHandle") or "").strip()
    if terminal_handle:
        messages.append(f"-> Feedback bridge registered (terminal {terminal_handle})")
    else:
        messages.append("-> Feedback bridge registered")
    return session_id, messages


def render_bridge_block(ctx: PlanContext, session_id: str) -> str:
    home = Path.home()
    return render_template(
        "plan-bridge.md.tpl",
        {
            "feedbackBridge": str(ctx.feedback_bridge),
            "sessionId": session_id,
            "feedbackPrefix": PLAN_FEEDBACK_PREFIX,
            "repoRoot": str(ctx.repo_root),
            "planPath": str(ctx.plan_path),
            "planHtmlPath": str(ctx.plan_html_path),
            "approvedPath": str(ctx.approved_path),
            "reportStyleCss": str(home / "Documents/orca-feedback-bridge/report-style.css"),
            "planReviewPanel": str(ctx.commands_home / "plan-review-panel.html"),
            "ticketId": ctx.ticket_id,
        },
    )


def render_plan_prompt(ctx: PlanContext, session_id: str | None) -> str:
    bridge_block = render_bridge_block(ctx, session_id) if session_id else ""
    return render_template(
        "plan-base.md.tpl",
        {
            "repoRoot": str(ctx.repo_root),
            "planPath": str(ctx.plan_path),
            "bridgeBlock": bridge_block,
        },
    )


def start_plan(ticket: str, *, replan: bool) -> dict:
    ctx = PlanContext.for_ticket(ticket)
    messages: list[str] = []

    if ctx.is_approved() and not replan:
        messages.append(f"-> Approved plan already exists for {ticket}.")
        messages.append(f"-> Plan store ({ctx.store}): {ctx.plan_dir}")
        messages.append(f"-> Implementation worktree: {ctx.repo_root}")
        return {
            "alreadyApproved": True,
            "context": ctx.to_dict(),
            "sessionId": None,
            "prompt": None,
            "messages": messages,
        }

    messages.extend(prepare(ctx, replan=replan))
    session_id, bridge_messages = register_bridge(ctx)
    messages.extend(bridge_messages)
    prompt = render_plan_prompt(ctx, session_id)
    return {
        "alreadyApproved": False,
        "context": ctx.to_dict(),
        "sessionId": session_id,
        "prompt": prompt,
        "messages": messages,
    }


def validate_handoff(ticket: str) -> dict:
    ctx = PlanContext.for_ticket(ticket)
    messages = [
        f"-> Implementation worktree: {ctx.repo_root}",
        f"-> Plan store ({ctx.store}): {ctx.plan_dir}",
    ]
    if not ctx.has_plan():
        raise SystemExit(
            f"Error: Plan not found at {ctx.plan_path}\n"
            f"   Run agent-plan {ticket} first."
        )
    if not ctx.is_approved():
        raise SystemExit(
            f"Error: Plan not approved yet (missing {ctx.approved_path}).\n"
            f"   Approve in the HTML review panel, or agent-plan --replan {ticket} to continue planning."
        )
    return {"ok": True, "context": ctx.to_dict(), "messages": messages}


def post_plan(ticket: str, *, auto_handoff: bool) -> dict:
    ctx = PlanContext.for_ticket(ticket)
    messages: list[str] = []
    approved = ctx.is_approved()
    if not auto_handoff:
        messages.append("-> Skipping automatic handoff (--no-handoff).")
        return {
            "approved": approved,
            "shouldHandoff": False,
            "context": ctx.to_dict(),
            "messages": messages,
        }
    if not approved:
        messages.append(f"-> Plan not approved yet (missing {ctx.approved_path}).")
        messages.append(f"   Approve in the HTML review panel, then run: agent-handoff {ticket}")
        messages.append(f"   Or implement manually: agent-write --plan '{ctx.plan_path}'")
        return {
            "approved": False,
            "shouldHandoff": False,
            "context": ctx.to_dict(),
            "messages": messages,
        }
    return {
        "approved": True,
        "shouldHandoff": True,
        "context": ctx.to_dict(),
        "messages": messages,
    }


def emit(payload: dict) -> int:
    print(json.dumps(payload, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan lifecycle for agent-commands")
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="prepare plan store, register bridge, render prompt")
    p_start.add_argument("ticket")
    p_start.add_argument("--replan", action="store_true")
    p_start.set_defaults(
        func=lambda a: emit(start_plan(a.ticket, replan=a.replan))
    )

    p_handoff = sub.add_parser("handoff-check", help="validate plan exists and is approved")
    p_handoff.add_argument("ticket")
    p_handoff.set_defaults(func=lambda a: emit(validate_handoff(a.ticket)))

    p_post = sub.add_parser("post-plan", help="check approval after cursor-agent exits")
    p_post.add_argument("ticket")
    p_post.add_argument("--auto-handoff", action="store_true")
    p_post.set_defaults(
        func=lambda a: emit(post_plan(a.ticket, auto_handoff=a.auto_handoff))
    )

    p_ctx = sub.add_parser("context", help="print PlanContext json for a ticket")
    p_ctx.add_argument("ticket")
    p_ctx.set_defaults(
        func=lambda a: emit({"context": PlanContext.for_ticket(a.ticket).to_dict()})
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

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
