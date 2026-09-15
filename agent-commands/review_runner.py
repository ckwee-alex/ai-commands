#!/usr/bin/env python3
"""Run agent-review — parse args, render prompt, dispatch cursor-agent."""

from __future__ import annotations

import sys

from cli_parse import parse_command
from cursor_dispatch import run_cursor_agent
from prompt_render import render_review_prompt


def run_review(argv: list[str]) -> int:
    parsed = parse_command("review", argv)
    if parsed.get("help"):
        return 2
    if parsed.get("error"):
        print(parsed["error"], file=sys.stderr)
        return 1

    prompts = list(parsed.get("prompts") or [])
    content = render_review_prompt()
    return run_cursor_agent(["--model", "claude-opus-5-thinking-max", content, *prompts])


def main() -> int:
    return run_review(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
