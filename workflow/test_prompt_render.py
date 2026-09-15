#!/usr/bin/env python3
"""Leftover {{variable}} placeholders must fail, not render as-is."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from .prompt_render import render_system_prompt
except ImportError:  # Direct execution from workflow/.
    from prompt_render import render_system_prompt


class LeftoverPlaceholderTests(unittest.TestCase):
    def test_missing_template_variable_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts = Path(tmp) / "system-prompts"
            prompts.mkdir()
            (prompts / "write.md.tpl").write_text(
                "Request: {{userRequest}}\nPlan: {{planPath}}\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                with self.assertRaisesRegex(SystemExit, "missing template variables"):
                    render_system_prompt("write", {"userRequest": "implement it"})

    def test_non_word_placeholder_is_treated_as_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts = Path(tmp) / "system-prompts"
            prompts.mkdir()
            (prompts / "write.md.tpl").write_text("Plan: {{plan-path}}\n", encoding="utf-8")
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                with self.assertRaisesRegex(SystemExit, "plan-path"):
                    render_system_prompt("write", {})

    def test_resolved_template_has_no_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts = Path(tmp) / "system-prompts"
            prompts.mkdir()
            (prompts / "review.md.tpl").write_text(
                "Request: {{userRequest}}\nPlan: {{planPath}}\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                rendered = render_system_prompt(
                    "review",
                    {"userRequest": "review it", "planPath": "/tmp/plan.md"},
                )
        self.assertEqual(rendered, "Request: review it\nPlan: /tmp/plan.md\n")
        self.assertNotIn("{{", rendered)


if __name__ == "__main__":
    unittest.main()
