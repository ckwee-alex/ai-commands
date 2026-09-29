#!/usr/bin/env python3
"""Shared {{variable}} rendering for workflow/system-prompts/*.md.tpl.

One complete template per role (plan, write, review) rendered identically by
both the Claude and Pi runners as --append-system-prompt. Every {{variable}}
must resolve; a leftover placeholder is a bug in the caller, not the template.
"""

from __future__ import annotations

import re
from pathlib import Path

try:
    from .plan_store import workflow_home
except ImportError:  # executed as a top-level module, not a package
    from plan_store import workflow_home  # type: ignore[no-redef]

_VAR_RE = re.compile(r"\{\{([^}]+)\}\}")


def system_prompts_dir() -> Path:
    return workflow_home() / "system-prompts"


def render_system_prompt(role: str, values: dict[str, str]) -> str:
    path = system_prompts_dir() / f"{role}.md.tpl"
    if not path.is_file():
        raise SystemExit(f"system prompt template not found: {path}")
    text = path.read_text(encoding="utf-8")
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key not in values:
            missing.append(key)
            return match.group(0)
        return values[key]

    rendered = _VAR_RE.sub(replace, text)
    if missing:
        raise SystemExit(
            f"missing template variables for {role}.md.tpl: {', '.join(sorted(set(missing)))}"
        )
    return rendered
