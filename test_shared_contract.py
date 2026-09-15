#!/usr/bin/env python3
"""Cross-adapter contract: Claude Enterprise and Pi/LiteLLM share a plan store,
stylesheet, system-prompt templates, and runner plumbing — but never credentials
or writer selection."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
HOMES = {
    "AI_WORKFLOW_HOME": str(ROOT / "workflow"),
    "CLAUDE_COMMANDS_HOME": str(ROOT / "claude-commands"),
    "PI_COMMANDS_HOME": str(ROOT / "pi-commands"),
}
LITELLM_ENV = {
    "LITELLM_BASE_URL": "https://litellm.internal.example.com",
    "LITELLM_VIRTUAL_KEY": "sk-litellm-test-key",
    "PI_PLAN_MODEL": "litellm-claude-sonnet",
    "PI_WRITE_MODEL": "litellm-claude-sonnet",
    "PI_REVIEW_MODEL": "litellm-gpt-5",
}
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "claude-commands"))
sys.path.insert(0, str(ROOT / "pi-commands"))

from workflow import plan_store, runner_common  # noqa: E402
from workflow.plan_store import plan_dir_for, report_style_css, workflow_home  # noqa: E402
from workflow.prompt_render import render_system_prompt, system_prompts_dir  # noqa: E402

CLAUDE_SOURCE = (ROOT / "claude-commands" / "claude_runner.py").read_text(encoding="utf-8")
PI_SOURCE = (ROOT / "pi-commands" / "pi_runner.py").read_text(encoding="utf-8")


class SharedContractTests(unittest.TestCase):
    def test_claude_and_pi_resolve_the_same_plan_dir(self) -> None:
        import claude_runner
        import pi_runner

        with tempfile.TemporaryDirectory() as tmp:
            env = {**HOMES, "AI_WORKFLOW_HOME": tmp}
            with patch.dict(os.environ, env):
                ticket = "LOAN-800"
                expected = Path(tmp) / "plans" / ticket
                self.assertEqual(plan_dir_for(ticket), expected)
                # Both runners write plan metadata through the one shared store.
                self.assertIs(claude_runner.write_meta, plan_store.write_meta)
                self.assertIs(pi_runner.write_meta, plan_store.write_meta)

    def test_both_adapters_use_the_workflow_stylesheet(self) -> None:
        with patch.dict(os.environ, HOMES):
            css = workflow_home() / "report-style.css"
            self.assertTrue(css.is_file())
            self.assertEqual(report_style_css(), css)
            # plan_prompt_values is the only producer of reportStyleCss for both.
            request = runner_common.PlanRequest(
                ticket="LOAN-800", prompts=[], paths=plan_store.plan_paths("LOAN-800")
            )
            values = runner_common.plan_prompt_values(request, handoff_command="x")
            self.assertEqual(values["reportStyleCss"], str(css))
        self.assertFalse(
            (ROOT / "pi-commands" / "report-style.css").exists(),
            "report styles must have one source of truth under workflow/",
        )
        self.assertFalse((ROOT / "claude-commands" / "report-style.css").exists())

    def test_write_prompts_share_one_template_and_accept_the_same_plan(self) -> None:
        import claude_runner
        import pi_runner

        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-801" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# approved\n", encoding="utf-8")
            with patch.dict(os.environ, HOMES):
                claude_values, claude_ticket = runner_common.write_prompt_values(
                    str(plan), ["implement it"], patch_log_command=claude_runner.patch_log_command
                )
                pi_values, pi_ticket = runner_common.write_prompt_values(
                    str(plan), ["implement it"], patch_log_command=pi_runner.patch_log_command
                )
                claude = render_system_prompt("write", claude_values)
                pi = render_system_prompt("write", pi_values)
        self.assertEqual(claude_ticket, "LOAN-801")
        self.assertEqual(pi_ticket, "LOAN-801")
        # Same template; only the patch-log command differs (each runner's own file).
        self.assertEqual(
            claude.replace(claude_values["patchLogCommand"], "PATCH_LOG"),
            pi.replace(pi_values["patchLogCommand"], "PATCH_LOG"),
            "both adapters must render the exact same template",
        )
        self.assertIn("claude_runner.py patch-log", claude)
        self.assertIn("pi_runner.py patch-log", pi)
        self.assertIn("Invoke `/repo-convention-precedence`", claude)
        self.assertIn("invoke `/create-tests`", claude)
        self.assertIn(str(plan.resolve()), claude)

    def test_review_prompts_share_one_template_with_one_harness_sentence(self) -> None:
        import claude_runner
        import pi_runner

        with patch.dict(os.environ, HOMES):
            claude = render_system_prompt(
                "review",
                runner_common.review_prompt_values(
                    ["review it"], "", review_evidence=claude_runner.REVIEW_EVIDENCE
                ),
            )
            pi = render_system_prompt(
                "review",
                runner_common.review_prompt_values(
                    ["review it"], "", review_evidence=pi_runner.REVIEW_EVIDENCE
                ),
            )
        self.assertEqual(
            claude.replace(claude_runner.REVIEW_EVIDENCE, "EVIDENCE"),
            pi.replace(pi_runner.REVIEW_EVIDENCE, "EVIDENCE"),
            "review templates may differ only in the {{reviewEvidence}} sentence",
        )
        self.assertIn("gh stack view", claude)
        self.assertNotIn("gh stack view", pi)

    def test_no_adapter_specific_prompt_trees_remain(self) -> None:
        self.assertFalse((ROOT / "claude-commands" / "prompts").exists())
        self.assertFalse((ROOT / "pi-commands" / "prompts").exists())
        self.assertFalse((ROOT / "workflow" / "house-rules").exists())
        with patch.dict(os.environ, HOMES):
            for role in ("plan", "write", "review"):
                self.assertTrue((system_prompts_dir() / f"{role}.md.tpl").is_file())


class CredentialIsolationTests(unittest.TestCase):
    """The two harnesses must never be able to leak the other's credentials."""

    def test_pi_env_never_carries_claude_variables(self) -> None:
        import pi_runner

        with patch.dict(
            os.environ,
            {
                **HOMES,
                **LITELLM_ENV,
                "CLAUDE_WRITE_MODEL": "sonnet",
                "ANTHROPIC_API_KEY": "sk-ant-personal",
            },
        ):
            env = pi_runner.pi_environment()
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual(env["LITELLM_VIRTUAL_KEY"], LITELLM_ENV["LITELLM_VIRTUAL_KEY"])

    def test_claude_env_never_carries_litellm_or_pi_variables(self) -> None:
        import claude_runner

        with patch.dict(
            os.environ,
            {
                **HOMES,
                **LITELLM_ENV,
                "PI_PLAN_THINKING": "high",
                "CLAUDE_WRITE_MODEL": "sonnet",
            },
        ):
            env = claude_runner.claude_environment()
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertNotIn("LITELLM_BASE_URL", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertNotIn("PI_PLAN_THINKING", env)
        self.assertEqual(env["CLAUDE_WRITE_MODEL"], "sonnet")

    def test_runners_never_import_each_other(self) -> None:
        import_pi = re.compile(r"^\s*(?:from|import)\s+pi_runner\b", re.MULTILINE)
        import_claude = re.compile(r"^\s*(?:from|import)\s+claude_runner\b", re.MULTILINE)
        self.assertIsNone(import_pi.search(CLAUDE_SOURCE))
        self.assertIsNone(import_claude.search(PI_SOURCE))
        # No LITELLM_*/PI_* environment variable is ever read from claude_runner.py.
        self.assertNotIn('os.environ.get("LITELLM_', CLAUDE_SOURCE)
        self.assertNotIn('os.environ.get("PI_', CLAUDE_SOURCE)

    def test_shared_plumbing_reads_no_harness_credentials(self) -> None:
        common_source = (ROOT / "workflow" / "runner_common.py").read_text(encoding="utf-8")
        for prefix in ("CLAUDE_", "LITELLM_", "PI_"):
            self.assertNotIn(f'os.environ.get("{prefix}', common_source)
            self.assertNotIn(f'os.environ["{prefix}', common_source)

    def test_handoff_writer_is_fixed_per_adapter_not_selectable(self) -> None:
        import claude_runner
        import pi_runner

        # Cross-runner --runner selection must be gone from both adapters.
        self.assertNotIn("--runner", PI_SOURCE)
        self.assertNotIn("--runner", CLAUDE_SOURCE)
        # Each adapter pins its own writer at the call site and never names the other's.
        self.assertIn('write_command="pi-write"', PI_SOURCE)
        self.assertNotIn('write_command="claude-write"', PI_SOURCE)
        self.assertIn('write_command="claude-write"', CLAUDE_SOURCE)
        self.assertNotIn('write_command="pi-write"', CLAUDE_SOURCE)
        for module in (claude_runner, pi_runner):
            with self.subTest(module=module.__name__):
                import inspect

                params = inspect.signature(module.run_handoff_for).parameters
                self.assertEqual(list(params), ["ticket"])


class PlanRenderContractTests(unittest.TestCase):
    """Both adapters must hand-author plan.html via impl-plan-html and keep it in forward sync."""

    def _render(self, handoff_command: str) -> str:
        request = runner_common.PlanRequest(
            ticket="LOAN-900", prompts=["plan it"], paths=plan_store.plan_paths("LOAN-900")
        )
        return render_system_prompt(
            "plan", runner_common.plan_prompt_values(request, handoff_command=handoff_command)
        )

    def test_plan_templates_resolve_every_variable_for_both_adapters(self) -> None:
        with patch.dict(os.environ, HOMES):
            rendered = {
                "claude": self._render("claude-handoff LOAN-900"),
                "pi": self._render("pi-handoff LOAN-900"),
            }
        for name, text in rendered.items():
            with self.subTest(adapter=name):
                self.assertNotIn("{{", text, f"unresolved variable in {name} plan template")
                self.assertIn(f"{name}-handoff LOAN-900", text)

    def test_plan_templates_reference_impl_plan_html(self) -> None:
        with patch.dict(os.environ, HOMES):
            rendered = {
                "claude": self._render("claude-handoff LOAN-900"),
                "pi": self._render("pi-handoff LOAN-900"),
            }
        for name, text in rendered.items():
            with self.subTest(adapter=name):
                self.assertIn("impl-plan-html", text)
                self.assertIn("forward", text)


if __name__ == "__main__":
    unittest.main()
