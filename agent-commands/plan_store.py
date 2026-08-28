#!/usr/bin/env python3
"""Cursor adapter entry for the shared plan store."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from workflow.plan_store import (  # noqa: E402
    META_CORE_KEYS,
    PlanInputs,
    cmd_patch_implementation_log,
    implementation_log_path_for_plan,
    is_valid_ticket,
    merge_implementation_log,
    migrate_meta_extras_to_implementation_log,
    plan_context_from_path,
    plan_dir_for,
    plan_paths,
    read_implementation_log,
    report_style_css,
    resolve_plan_inputs,
    resolve_ticket,
    ticket_from_plan_path,
    workflow_home,
    write_meta,
    main as shared_main,
)


def commands_home() -> Path:
    base = os.environ.get("AGENT_COMMANDS_HOME", "").strip() or str(
        Path.home() / "Documents" / "ai-commands" / "agent-commands"
    )
    return Path(base)


def main() -> int:
    return shared_main()


if __name__ == "__main__":
    raise SystemExit(main())
