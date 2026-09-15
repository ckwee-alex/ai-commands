#!/usr/bin/env python3
"""Run agent-write — parse args, render prompt, dispatch cursor-agent."""

from __future__ import annotations

import sys
from pathlib import Path

from cli_parse import parse_command
from cursor_dispatch import run_cursor_agent
from prompt_render import render_write_prompt


def run_write(argv: list[str]) -> int:
    parsed = parse_command("write", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    plan_path = (parsed.get("options") or {}).get("plan", "").strip()
    prompts = list(parsed.get("prompts") or [])
    if plan_path:
        plan_path = str(Path(plan_path).resolve())

    content = render_write_prompt(plan_path=plan_path or None)
    args = list(prompts)
    if plan_path and not args:
        args = [f"Implement the specifications in {plan_path}"]

    return run_cursor_agent(["--model", "claude-sonnet-5-max", content, *args])


def main() -> int:
    return run_write(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
