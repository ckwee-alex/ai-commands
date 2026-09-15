#!/usr/bin/env python3
"""Plan store — paths, ticket resolution, meta.json (library module)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

TICKET_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
TICKET_IN_TEXT_RE = re.compile(r"([A-Z][A-Z0-9]+-\d+)")


def commands_home() -> Path:
    base = os.environ.get("AGENT_COMMANDS_HOME", "").strip() or str(
        Path.home() / "Documents" / "agent-commands"
    )
    return Path(base)


def plan_store_mode() -> str:
    return os.environ.get("AGENT_COMMANDS_PLAN_STORE", "documents")


def is_valid_ticket(ticket: str) -> bool:
    return bool(TICKET_RE.match(ticket))


def plan_dir_for(ticket: str) -> Path:
    if plan_store_mode() == "repo":
        return Path("docs/plans") / ticket
    if plan_store_mode() != "documents":
        raise ValueError(f"unknown AGENT_COMMANDS_PLAN_STORE={plan_store_mode()!r}")
    return commands_home() / "plans" / ticket


def plan_paths(ticket: str) -> dict[str, str]:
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
    if explicit and is_valid_ticket(explicit):
        return explicit
    for arg in args:
        if is_valid_ticket(arg):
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


@dataclass(frozen=True)
class PlanInputs:
    ticket: str | None
    prompts: list[str]
    ticket_inferred: bool = False


def resolve_plan_inputs(
    *,
    explicit_ticket: str | None,
    positional: list[str],
    prompt_file: str | None = None,
    stdin_text: str | None = None,
) -> PlanInputs:
    prompts = list(positional)
    if prompt_file:
        path = Path(prompt_file)
        if not path.is_file():
            raise ValueError(f"prompt file not found: {prompt_file}")
        prompts.append(path.read_text(encoding="utf-8"))

    ticket = (explicit_ticket or "").strip() or None
    if ticket and not is_valid_ticket(ticket):
        raise ValueError(
            f"'{ticket}' is not a valid ticket id (expected LOAN-12345). "
            "Use --ticket LOAN-12345 or include a Jira browse URL in the prompt."
        )

    if not ticket and len(prompts) == 1 and is_valid_ticket(prompts[0]):
        ticket = prompts[0]
        prompts = []

    if stdin_text is not None and stdin_text.strip():
        prompts = prompts + [stdin_text] if prompts else [stdin_text]

    ticket_inferred = False
    if not ticket:
        ticket = resolve_ticket(None, prompts)
        if ticket:
            ticket_inferred = True

    return PlanInputs(ticket=ticket, prompts=prompts, ticket_inferred=ticket_inferred)


def write_meta(ticket: str) -> None:
    ctx = plan_paths(ticket)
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
