"""Static system prompts and a generated per-run context block.

Claude receives the static plan and write prompts verbatim via
--append-system-prompt. The ticket, paths, and user request go into a separate
context block in the user message.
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
