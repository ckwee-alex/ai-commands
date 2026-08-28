#!/usr/bin/env python3
"""Plan lifecycle orchestration for agent-plan and agent-handoff."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from plan_store import commands_home, plan_paths, write_meta
from prompt_render import render_house_rules, render_template


@dataclass(frozen=True)
class PlanContext:
    ticket_id: str
    plan_dir: Path
    plan_path: Path
    plan_html_path: Path
    approved_path: Path
    meta_path: Path
    implementation_log_path: Path
    repo_root: Path
    store: str
    commands_home: Path

    @classmethod
    def for_ticket(cls, ticket: str) -> PlanContext:
        raw = plan_paths(ticket)
        repo_root = Path(raw["repoRoot"])
        meta_path = Path(raw["metaPath"])
        if meta_path.is_file():
            try:
                metadata = json.loads(meta_path.read_text(encoding="utf-8"))
                recorded_root = metadata.get("repoRoot") if isinstance(metadata, dict) else None
                if isinstance(recorded_root, str) and recorded_root.strip():
                    repo_root = Path(recorded_root).expanduser().resolve()
            except (json.JSONDecodeError, OSError):
                pass
        return cls(
            ticket_id=ticket,
            plan_dir=Path(raw["planDir"]),
            plan_path=Path(raw["planPath"]),
            plan_html_path=Path(raw["planHtmlPath"]),
            approved_path=Path(raw["approvedPath"]),
            meta_path=Path(raw["metaPath"]),
            implementation_log_path=Path(raw["implementationLogPath"]),
            repo_root=repo_root,
            store=raw["store"],
            commands_home=commands_home(),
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
            "implementationLogPath": str(self.implementation_log_path),
            "repoRoot": str(self.repo_root),
            "store": self.store,
            "commandsHome": str(self.commands_home),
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


def render_html_block(ctx: PlanContext) -> str:
    return render_template(
        "plan-html.md.tpl",
        {
            "repoRoot": str(ctx.repo_root),
            "planPath": str(ctx.plan_path),
            "planHtmlPath": str(ctx.plan_html_path),
            "approvedPath": str(ctx.approved_path),
            "reportStyleCss": str(commands_home() / "report-style.css"),
            "ticketId": ctx.ticket_id,
        },
    )


def render_plan_prompt(ctx: PlanContext) -> str:
    adapter_prompt = render_template(
        "plan-base.md.tpl",
        {
            "repoRoot": str(ctx.repo_root),
            "planPath": str(ctx.plan_path),
            "htmlBlock": render_html_block(ctx),
        },
    )
    return f"{render_house_rules('plan').rstrip()}\n\n{adapter_prompt.lstrip()}"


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
            "prompt": None,
            "messages": messages,
        }

    messages.extend(prepare(ctx, replan=replan))
    return {
        "alreadyApproved": False,
        "context": ctx.to_dict(),
        "prompt": render_plan_prompt(ctx),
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
            f"   Approve in the planning terminal, then run: agent-handoff {ticket}\n"
            f"   Or replan: agent-plan --replan {ticket}"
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
        messages.append(f"   Approve in the planning terminal, then run: agent-handoff {ticket}")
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
