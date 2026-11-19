#!/usr/bin/env python3.15
"""System prompts are loaded verbatim; per-run facts render as a separate context block."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from .prompt_render import load_system_prompt, render_context
except ImportError:  # Direct execution from workflow/.
    from prompt_render import load_system_prompt, render_context


class LoadSystemPromptTests(unittest.TestCase):
    def test_missing_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "system-prompts").mkdir()
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                with self.assertRaisesRegex(SystemExit, "system prompt not found"):
                    load_system_prompt("write")

    def test_file_is_read_verbatim_without_substitution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts = Path(tmp) / "system-prompts"
            prompts.mkdir()
            content = "Static instructions.\nNo {{placeholders}} are ever substituted here.\n"
            (prompts / "write.md").write_text(content, encoding="utf-8")
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                self.assertEqual(load_system_prompt("write"), content)


class RenderContextTests(unittest.TestCase):
    def test_renders_pairs_in_order(self) -> None:
        rendered = render_context([("Ticket", "LOAN-501"), ("Plan path", "/tmp/plan.md")])
        self.assertEqual(
            rendered,
            "Task context:\n- Ticket: LOAN-501\n- Plan path: /tmp/plan.md",
        )

    def test_empty_values_are_skipped(self) -> None:
        rendered = render_context([("Ticket", "LOAN-501"), ("Plan path", "")])
        self.assertEqual(rendered, "Task context:\n- Ticket: LOAN-501")
        self.assertNotIn("Plan path", rendered)

    def test_all_empty_values_render_nothing(self) -> None:
        self.assertEqual(render_context([("Plan path", ""), ("Plan directory", "")]), "")

    def test_output_never_contains_stray_braces(self) -> None:
        rendered = render_context([("User request", "use {{curly}} braces literally")])
        self.assertIn("{{curly}}", rendered)


if __name__ == "__main__":
    unittest.main()
