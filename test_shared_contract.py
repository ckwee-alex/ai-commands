#!/usr/bin/env python3
"""Cross-adapter contract: same plan store, stylesheet, and write house rules."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
HOMES = {
    "AI_WORKFLOW_HOME": str(ROOT / "workflow"),
    "AGENT_COMMANDS_HOME": str(ROOT / "agent-commands"),
    "CLAUDE_COMMANDS_HOME": str(ROOT / "claude-commands"),
}
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "agent-commands"))
sys.path.insert(0, str(ROOT / "claude-commands"))

from workflow.plan_store import plan_dir_for, report_style_css, workflow_home  # noqa: E402


class SharedContractTests(unittest.TestCase):
    def test_cursor_and_claude_resolve_the_same_plan_dir(self) -> None:
        import claude_runner
        import plan_store as agent_store

        with tempfile.TemporaryDirectory() as tmp:
            env = {**HOMES, "AI_WORKFLOW_HOME": tmp}
            with patch.dict(os.environ, env):
                ticket = "LOAN-800"
                expected = Path(tmp) / "plans" / ticket
                self.assertEqual(plan_dir_for(ticket), expected)
                self.assertEqual(agent_store.plan_dir_for(ticket), expected)
                self.assertEqual(claude_runner.plan_dir(ticket), expected)

    def test_both_adapters_use_the_workflow_stylesheet(self) -> None:
        import claude_runner
        import plan_store as agent_store

        with patch.dict(os.environ, HOMES):
            css = workflow_home() / "report-style.css"
            self.assertTrue(css.is_file())
            self.assertEqual(report_style_css(), css)
            self.assertEqual(agent_store.report_style_css(), css)
            self.assertEqual(claude_runner.report_style_css(), css)
        leftover = ROOT / "agent-commands" / "report-style.css"
        self.assertEqual(
            leftover.read_text(encoding="utf-8"),
            (ROOT / "workflow" / "report-style.css").read_text(encoding="utf-8"),
            "agent-commands/report-style.css must stay identical for workspace_cleanup",
        )

    def test_write_prompts_share_house_rules_and_accept_the_same_plan(self) -> None:
        import claude_runner
        from prompt_render import render_write_prompt

        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-801" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# approved\n", encoding="utf-8")
            with patch.dict(os.environ, HOMES):
                cursor = render_write_prompt(plan_path=str(plan))
                claude = claude_runner.render_workflow_prompt(
                    "write",
                    {
                        "userRequest": "implement it",
                        "planPath": str(plan.resolve()),
                        "planDir": str(plan.parent),
                        "implementationLogPath": str(plan.parent / "implementation-log.json"),
                        "metaPath": str(plan.parent / "meta.json"),
                        "commandsHome": str(ROOT / "claude-commands"),
                    },
                )
        self.assertIn("Invoke `/repo-convention-precedence`", cursor)
        self.assertIn("Invoke `/repo-convention-precedence`", claude)
        self.assertIn("invoke `/create-tests`", cursor)
        self.assertIn("invoke `/create-tests`", claude)
        self.assertIn(str(plan.resolve()), cursor)
        self.assertIn(str(plan.resolve()), claude)



class PlanRenderContractTests(unittest.TestCase):
    """Both adapters must delegate plan.html to the renderer, not author it."""

    def _values(self) -> dict[str, str]:
        import claude_runner
        from workflow.plan_store import plan_paths

        return {
            **plan_paths("LOAN-900"),
            "commandsHome": str(claude_runner.commands_home()),
            "reportStyleCss": str(report_style_css()),
            "userRequest": "plan it",
            "htmlBlock": "",
        }

    def test_plan_templates_resolve_every_variable(self) -> None:
        import claude_runner
        import prompt_render

        with patch.dict(os.environ, HOMES):
            values = self._values()
            claude = claude_runner.render_workflow_prompt("plan", values)
            cursor = prompt_render.render_template("plan-html.md.tpl", values)
        for name, rendered in (("claude", claude), ("cursor", cursor)):
            with self.subTest(adapter=name):
                self.assertNotIn("{{", rendered, f"unresolved variable in {name} plan template")

    def test_plan_templates_call_the_renderer(self) -> None:
        import claude_runner
        import prompt_render

        with patch.dict(os.environ, HOMES):
            values = self._values()
            claude = claude_runner.render_workflow_prompt("plan", values)
            cursor = prompt_render.render_template("plan-html.md.tpl", values)
        for name, rendered in (("claude", claude), ("cursor", cursor)):
            with self.subTest(adapter=name):
                self.assertIn("render_plan.py", rendered)

    def test_renderer_ships_beside_the_house_rules(self) -> None:
        with patch.dict(os.environ, HOMES):
            self.assertTrue((workflow_home() / "render_plan.py").is_file())

if __name__ == "__main__":
    unittest.main()
