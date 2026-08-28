#!/usr/bin/env python3
"""Render agent-commands prompt templates from prompts/."""

from __future__ import annotations

import re
from pathlib import Path

from plan_store import commands_home, plan_context_from_path, workflow_home

_VAR_RE = re.compile(r"\{\{(\w+)\}\}")


def prompts_dir() -> Path:
    return commands_home() / "prompts"


def render_house_rules(name: str) -> str:
    path = workflow_home() / "house-rules" / f"{name}.md"
    if not path.is_file():
        raise SystemExit(f"shared house rules not found: {path}")
    return path.read_text(encoding="utf-8")


def render_template(name: str, variables: dict[str, str] | None = None) -> str:
    path = prompts_dir() / name
    if not path.is_file():
        raise SystemExit(f"prompt template not found: {path}")
    text = path.read_text(encoding="utf-8")
    variables = variables or {}
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in variables:
            missing.append(key)
            return match.group(0)
        return variables[key]

    rendered = _VAR_RE.sub(replace, text)
    if missing:
        raise SystemExit(f"missing template variables for {name}: {', '.join(sorted(set(missing)))}")
    return rendered


def render_write_prompt(*, plan_path: str | None = None) -> str:
    base = f"{render_house_rules('write').rstrip()}\n\n{render_template('write.md').lstrip()}"
    if not plan_path:
        return base
    suffix = render_template("write-plan-suffix.md.tpl", plan_context_from_path(plan_path))
    return f"{base.rstrip()}\n\n{suffix}"


def render_review_prompt(*, plan_path: str | None = None) -> str:
    shared = render_house_rules("review").rstrip()
    adapter = render_template("review.md").lstrip()
    plan = (
        f"\n\n# Approved plan\n\nReview the implementation against: **{Path(plan_path).resolve()}**"
        if plan_path
        else ""
    )
    return f"{shared}\n\n{adapter}{plan}"
