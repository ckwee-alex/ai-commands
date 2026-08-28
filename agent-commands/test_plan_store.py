#!/usr/bin/env python3
"""Behavioral tests for plan_store.resolve_plan_inputs (matches legacy zsh rules)."""

from __future__ import annotations

import unittest

import json
import os
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from cli_parse import parse_command
from plan_store import (
    PlanInputs,
    implementation_log_path_for_plan,
    merge_implementation_log,
    migrate_meta_extras_to_implementation_log,
    plan_dir_for,
    plan_context_from_path,
    read_implementation_log,
    resolve_plan_inputs,
    ticket_from_plan_path,
    workflow_home,
    META_CORE_KEYS,
)
from prompt_render import render_house_rules, render_review_prompt, render_write_prompt

SHARED_WORKFLOW_HOME = Path(__file__).resolve().parent.parent / "workflow"
AGENT_ADAPTER_HOME = Path(__file__).resolve().parent
ADAPTER_ENV = {
    "AI_WORKFLOW_HOME": str(SHARED_WORKFLOW_HOME),
    "AGENT_COMMANDS_HOME": str(AGENT_ADAPTER_HOME),
}


class ResolvePlanInputsTests(unittest.TestCase):
    def test_explicit_ticket_with_stdin_prompt(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket="LOAN-100",
            positional=[],
            stdin_text="groom notes",
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-100", prompts=["groom notes"], ticket_inferred=False),
        )

    def test_lone_positional_ticket_plus_stdin(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["LOAN-200"],
            stdin_text="heredoc body",
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-200", prompts=["heredoc body"], ticket_inferred=False),
        )

    def test_lone_positional_ticket_no_stdin(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["LOAN-300"],
            stdin_text=None,
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-300", prompts=[], ticket_inferred=False),
        )

    def test_jira_url_in_prompt_infers_ticket(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["https://moneylion.atlassian.net/browse/LOAN-400 notes"],
            stdin_text=None,
        )
        self.assertEqual(inputs.ticket, "LOAN-400")
        self.assertTrue(inputs.ticket_inferred)
        self.assertEqual(len(inputs.prompts), 1)

    def test_prompt_file_appended(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as tmp:
            tmp.write("file body")
            path = tmp.name
        try:
            inputs = resolve_plan_inputs(
                explicit_ticket="LOAN-500",
                positional=["arg prompt"],
                prompt_file=path,
            )
            self.assertEqual(inputs.prompts, ["arg prompt", "file body"])
        finally:
            Path(path).unlink(missing_ok=True)

    def test_missing_prompt_file(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            resolve_plan_inputs(
                explicit_ticket="LOAN-600",
                positional=[],
                prompt_file="/no/such/file.md",
            )
        self.assertIn("prompt file not found", str(ctx.exception))


class SharedWorkflowTests(unittest.TestCase):
    def test_plan_path_uses_shared_workflow_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                self.assertEqual(workflow_home(), Path(tmp))
                self.assertEqual(plan_dir_for("LOAN-700"), Path(tmp) / "plans" / "LOAN-700")

    def test_write_and_review_include_shared_house_rules(self) -> None:
        with patch.dict(os.environ, ADAPTER_ENV):
            write = render_write_prompt()
            review = render_review_prompt()
        self.assertIn("Invoke `/repo-convention-precedence`", write)
        self.assertIn("invoke `/create-tests`", write)
        self.assertIn("Invoke `/code-review`", review)
        self.assertIn("non-zero executed test count", review)

    def test_review_accepts_plan_from_shared_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-701" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# plan\n", encoding="utf-8")
            with patch.dict(os.environ, ADAPTER_ENV):
                self.assertIn(str(plan.resolve()), render_review_prompt(plan_path=str(plan)))
                self.assertIn(str(plan.resolve()), render_write_prompt(plan_path=str(plan)))

    def test_handoff_can_select_claude_writer(self) -> None:
        parsed = parse_command("handoff", ["--runner", "claude", "LOAN-702"])
        self.assertEqual(parsed["options"], {"ticket": "LOAN-702", "runner": "claude"})


class ImplementationLogTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.plan_dir = Path(self.tmp.name) / "plans" / "LOAN-900"
        self.plan_dir.mkdir(parents=True)
        self.plan_path = self.plan_dir / "plan.md"
        self.plan_path.write_text("# plan\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_ticket_from_plan_path(self) -> None:
        self.assertEqual(ticket_from_plan_path(self.plan_path), "LOAN-900")
        self.assertIsNone(ticket_from_plan_path("/tmp/no-ticket/plan.md"))

    def test_plan_context_from_path(self) -> None:
        ctx = plan_context_from_path(self.plan_path)
        self.assertEqual(ctx["ticketId"], "LOAN-900")
        self.assertEqual(ctx["planPath"], str(self.plan_path.resolve()))
        self.assertTrue(ctx["implementationLogPath"].endswith("implementation-log.json"))

    def test_merge_and_read_implementation_log(self) -> None:
        log_path = implementation_log_path_for_plan(self.plan_path)
        merge_implementation_log(log_path, {"step1Status": "open"})
        merge_implementation_log(log_path, {"pr1": "https://example.com/pr/1"})
        payload = read_implementation_log(log_path)
        self.assertEqual(payload["step1Status"], "open")
        self.assertEqual(payload["pr1"], "https://example.com/pr/1")

    def test_migrate_meta_extras_to_implementation_log(self) -> None:
        meta_path = self.plan_dir / "meta.json"
        impl_path = self.plan_dir / "implementation-log.json"
        meta_path.write_text(
            json.dumps(
                {
                    "ticketId": "LOAN-900",
                    "repoRoot": "/repo",
                    "branch": "main",
                    "store": "documents",
                    "updatedAt": 1.0,
                    "pr99": "https://example.com/pr/99",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        migrated = migrate_meta_extras_to_implementation_log(meta_path, impl_path)
        self.assertTrue(migrated)
        self.assertEqual(read_implementation_log(impl_path)["pr99"], "https://example.com/pr/99")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(set(meta.keys()), META_CORE_KEYS)


class HouseRuleSkillTests(unittest.TestCase):
    """House rules must not name skills the model cannot invoke."""

    SKILL_REF = re.compile(r"`/([a-z][a-z0-9-]*)`")
    # Named deliberately as human-invoked-only, never as an instruction to invoke.
    ALLOWED_MENTIONS = {"wayfinder"}

    def _skills_root(self) -> Path | None:
        for candidate in (Path.home() / ".claude" / "skills", Path.home() / ".cursor" / "skills"):
            if candidate.is_dir():
                return candidate
        return None

    def test_house_rules_reference_only_model_invocable_skills(self) -> None:
        root = self._skills_root()
        if root is None:
            self.skipTest("no personal skills directory on this machine")
        with patch.dict(os.environ, ADAPTER_ENV):
            rules = {name: render_house_rules(name) for name in ("plan", "write", "review")}
        dead = []
        for phase, text in rules.items():
            for skill in sorted(set(self.SKILL_REF.findall(text))):
                if skill in self.ALLOWED_MENTIONS:
                    continue
                path = root / skill / "SKILL.md"
                if not path.is_file():
                    continue  # built-in or plugin skill, not a personal one
                if "disable-model-invocation: true" in path.read_text(encoding="utf-8"):
                    dead.append(f"{phase}.md -> /{skill}")
        self.assertEqual(dead, [], f"house rules name skills the model cannot invoke: {dead}")


if __name__ == "__main__":
    unittest.main()
