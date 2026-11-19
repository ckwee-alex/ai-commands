"""Plan fixtures for workflow and Claude command tests."""

from __future__ import annotations

import json
from pathlib import Path


def approved_plan(home: Path, ticket: str, *, repo: Path) -> Path:
    """Write plan.md, .approved, and meta.json under home/plans/<ticket>; return plan.md."""
    plan_dir = home / "plans" / ticket
    plan_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_dir / "plan.md"
    plan.write_text("# approved plan\n", encoding="utf-8")
    (plan_dir / ".approved").touch()
    (plan_dir / "meta.json").write_text(
        json.dumps({"ticketId": ticket, "repoRoot": str(repo), "branch": "main", "store": "documents"}),
        encoding="utf-8",
    )
    return plan


def rewrite_meta(plan: Path, **changes: object) -> None:
    meta_path = plan.parent / "meta.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    metadata.update(changes)
    meta_path.write_text(json.dumps(metadata), encoding="utf-8")
