#!/usr/bin/env python3
"""Static system prompts and a generated per-run context block.

One complete, static prompt per role (plan, write, review), loaded verbatim and
identically by both the Claude and Pi runners as --append-system-prompt. These
files hold no {{variable}} placeholders — they are safe to edit at any time
without touching any Python code. Everything that varies run-to-run (ticket,
paths, the user's request, harness-specific instructions) is instead formatted
by `render_context()` and appended to the phase's user-turn message.
"""

from __future__ import annotations

from pathlib import Path

try:
    from .plan_store import workflow_home
except ImportError:  # executed as a top-level module, not a package
    from plan_store import workflow_home  # type: ignore[no-redef]


def system_prompts_dir() -> Path:
    return workflow_home() / "system-prompts"


def load_system_prompt(role: str) -> str:
    path = system_prompts_dir() / f"{role}.md"
    if not path.is_file():
        raise SystemExit(f"system prompt not found: {path}")
    return path.read_text(encoding="utf-8")


def render_context(pairs: list[tuple[str, str]]) -> str:
    """Format labeled run-specific facts as a "Task context" block for the user turn.

    Pairs with an empty value are omitted (e.g. a plan path when no plan was
    given). Returns an empty string when every pair is empty.
    """
    lines = [f"- {label}: {value}" for label, value in pairs if value]
    if not lines:
        return ""
    return "\n".join(["Task context:", *lines])
