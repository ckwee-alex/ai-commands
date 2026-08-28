#!/usr/bin/env python3
"""Prevent live-automation instructions from drifting back to generated caches."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROMPTS = ROOT / "automation-prompts"


class AutomationPromptTests(unittest.TestCase):
    def test_digest_uses_markdown_source_and_deterministic_renderer(self) -> None:
        prompt = (PROMPTS / "confluence-reader-digest.md").read_text(encoding="utf-8")
        self.assertIn("Write only the canonical Markdown source", prompt)
        self.assertIn("render_digest.py", prompt)
        self.assertNotIn("yesterday's file", prompt)
        self.assertNotIn("agent-commands/report-style.css", prompt)

    def test_cleanup_delegates_to_build_apply_tool(self) -> None:
        prompt = (PROMPTS / "agent-session-cleanup.md").read_text(encoding="utf-8")
        self.assertIn("build_cleanup_review.py build", prompt)
        self.assertIn("Deletion happens only", prompt)
        self.assertNotIn("Canvas", prompt)
        self.assertNotIn("Proceed with Cleanup", prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
