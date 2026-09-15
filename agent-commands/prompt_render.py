#!/usr/bin/env python3
"""Render agent-commands prompt templates from prompts/."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from plan_store import commands_home

_VAR_RE = re.compile(r"\{\{(\w+)\}\}")


def prompts_dir() -> Path:
    return commands_home() / "prompts"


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
    base = render_template("write.md")
    if not plan_path:
        return base
    suffix = render_template("write-plan-suffix.md.tpl", {"planPath": plan_path})
    return f"{base.rstrip()}\n\n{suffix}"


def render_review_prompt() -> str:
    return render_template("review.md")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render agent-commands prompts")
    sub = parser.add_subparsers(dest="command", required=True)

    p_render = sub.add_parser("render", help="render a named prompt to stdout")
    p_render.add_argument("name", choices=["write", "review"])
    p_render.add_argument("--plan", default="", help="approved plan path for agent-write")
    p_render.set_defaults(
        func=lambda a: print(
            render_write_prompt(plan_path=a.plan or None)
            if a.name == "write"
            else render_review_prompt()
        )
        or 0
    )

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
