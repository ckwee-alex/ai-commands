#!/usr/bin/env python3
"""Fixtures shared by the runner, adapter, and contract test suites.

Not a test module (unittest discovery ignores it). Pure filesystem and dict
helpers: nothing here imports a runner, so it can be used from suites that load
`runner_common` as a top-level module as well as ones that load it as
`workflow.runner_common`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# A complete, valid models.env as pi_runner expects it. LiteLLM authentication
# itself is not part of this file anymore (native `/login litellm`), so this
# only carries the non-secret model/thinking selection pi_runner validates.
LITELLM_ENV = {
    "PI_PLAN_MODEL": "litellm-claude-sonnet",
    "PI_PLAN_THINKING": "high",
    "PI_WRITE_MODEL": "litellm-claude-sonnet",
    "PI_WRITE_THINKING": "medium",
    "PI_REVIEW_MODEL": "litellm-gpt-5",
    "PI_REVIEW_THINKING": "high",
}


def env_without(*names: str) -> dict[str, str]:
    """A copy of os.environ minus the named keys, for patch.dict(..., clear=True)."""
    return {k: v for k, v in os.environ.items() if k not in names}


def approved_plan(
    home: Path, ticket: str, *, repo: Path, branch: str = "main", store: str = "documents"
) -> Path:
    """Write plan.md, .approved, and meta.json under home/plans/<ticket>; return plan.md."""
    plan_dir = home / "plans" / ticket
    plan_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_dir / "plan.md"
    plan.write_text("# approved plan\n", encoding="utf-8")
    (plan_dir / ".approved").touch()
    (plan_dir / "meta.json").write_text(
        json.dumps({"ticketId": ticket, "repoRoot": str(repo), "branch": branch, "store": store}),
        encoding="utf-8",
    )
    return plan


def rewrite_meta(plan: Path, **changes: object) -> None:
    meta_path = plan.parent / "meta.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    metadata.update(changes)
    meta_path.write_text(json.dumps(metadata), encoding="utf-8")
