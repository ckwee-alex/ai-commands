"""Plan store paths, ticket resolution, and lifecycle metadata."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TICKET_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
TICKET_IN_TEXT_RE = re.compile(r"([A-Z][A-Z0-9]+-\d+)")
META_CORE_KEYS = frozenset({"ticketId", "repoRoot", "branch", "store", "updatedAt"})
STORE_NAME = "shared"


def workflow_home() -> Path:
    configured = os.environ.get("AI_WORKFLOW_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "workflow")


def report_style_css() -> Path:
    return workflow_home() / "report-style.css"


def is_valid_ticket(ticket: str) -> bool:
    return bool(TICKET_RE.fullmatch(ticket))


def meta_path(plan_dir: Path) -> Path:
    return plan_dir / "meta.json"


def implementation_log_path(plan_dir: Path) -> Path:
    return plan_dir / "implementation-log.json"


@dataclass(frozen=True)
class PlanPaths:
    """Every artifact of one ticket's plan directory, plus where it was resolved from.

    The lifecycle files are fixed names under `plan_dir`.
    """

    ticket: str
    plan_dir: Path
    workflow_home: Path
    repo_root: Path

    @property
    def plan(self) -> Path:
        return self.plan_dir / "plan.md"

    @property
    def plan_html(self) -> Path:
        return self.plan_dir / "plan.html"

    @property
    def approved(self) -> Path:
        return self.plan_dir / ".approved"

    @property
    def meta(self) -> Path:
        return meta_path(self.plan_dir)

    @property
    def implementation_log(self) -> Path:
        return implementation_log_path(self.plan_dir)

    def status_fields(self) -> dict[str, str]:
        """Return the existing field names used by `status --json`."""
        return {
            "ticketId": self.ticket,
            "planDir": str(self.plan_dir),
            "planPath": str(self.plan),
            "planHtmlPath": str(self.plan_html),
            "approvedPath": str(self.approved),
            "metaPath": str(self.meta),
            "implementationLogPath": str(self.implementation_log),
            "repoRoot": str(self.repo_root),
            "workflowHome": str(self.workflow_home),
            "store": STORE_NAME,
        }


def plan_paths(ticket: str) -> PlanPaths:
    home = workflow_home().resolve()
    return PlanPaths(
        ticket=ticket,
        plan_dir=(home / "plans" / ticket).resolve(),
        workflow_home=home,
        repo_root=Path.cwd().resolve(),
    )


# Keep agent credentials, including legacy gateway exports, out of Git.
_GIT_STRIPPED_PREFIXES = ("LITELLM_", "PI_", "CLAUDE_", "ANTHROPIC_")


def current_branch() -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(_GIT_STRIPPED_PREFIXES)}
    return subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    ).stdout.strip() or subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    ).stdout.strip()


def resolve_ticket(explicit: str | None, args: list[str]) -> str | None:
    if explicit:
        return explicit
    for arg in args:
        if is_valid_ticket(arg):
            return arg
        match = TICKET_IN_TEXT_RE.search(arg)
        if match:
            return match.group(1)
    match = TICKET_IN_TEXT_RE.search(current_branch() or "")
    return match.group(1) if match else None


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
        prompts.append(stdin_text)

    ticket_inferred = False
    if not ticket:
        ticket = resolve_ticket(None, prompts)
        if ticket:
            ticket_inferred = True

    return PlanInputs(ticket=ticket, prompts=prompts, ticket_inferred=ticket_inferred)


def ticket_from_plan_path(plan_path: str | Path) -> str | None:
    for part in Path(plan_path).resolve().parts:
        if is_valid_ticket(part):
            return part
    return None


def read_implementation_log(path: str | Path) -> dict:
    log_path = Path(path)
    if not log_path.is_file():
        return {}
    try:
        payload = json.loads(log_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def merge_implementation_log(path: str | Path, updates: dict) -> dict:
    if not isinstance(updates, dict):
        raise ValueError("implementation log updates must be a JSON object")
    log_path = Path(path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    payload = read_implementation_log(log_path)
    payload = {**payload, **updates}
    log_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def migrate_meta_extras_to_implementation_log(meta_path: Path, impl_path: Path) -> bool:
    """Move non-lifecycle keys from meta.json into implementation-log.json."""
    if not meta_path.is_file():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    if not isinstance(meta, dict):
        return False

    extras = {k: v for k, v in meta.items() if k not in META_CORE_KEYS}
    if not extras:
        return False

    merge_implementation_log(impl_path, extras)
    thin_meta = {k: meta[k] for k in META_CORE_KEYS if k in meta}
    meta_path.write_text(json.dumps(thin_meta, indent=2) + "\n", encoding="utf-8")
    return True


def write_meta(ticket: str) -> None:
    paths = plan_paths(ticket)
    path = paths.meta
    path.parent.mkdir(parents=True, exist_ok=True)
    migrate_meta_extras_to_implementation_log(path, paths.implementation_log)
    payload = {
        "ticketId": ticket,
        "repoRoot": str(paths.repo_root),
        "branch": current_branch(),
        "store": STORE_NAME,
        "updatedAt": time.time(),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def read_meta(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"Plan metadata not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"Invalid plan metadata at {path}: {error}") from error
    if not isinstance(payload, dict):
        raise SystemExit(f"Invalid plan metadata at {path}: expected an object")
    return payload
