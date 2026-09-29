#!/usr/bin/env python3
"""Behavioral tests for the shared plan store (paths, inputs, implementation log)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from .plan_store import (
        META_CORE_KEYS,
        PlanInputs,
        current_branch,
        implementation_log_path_for_plan,
        is_valid_ticket,
        merge_implementation_log,
        migrate_meta_extras_to_implementation_log,
        plan_context_from_path,
        plan_dir_for,
        plan_paths,
        read_implementation_log,
        read_meta,
        resolve_plan_inputs,
        resolve_ticket,
        ticket_from_plan_path,
        workflow_home,
        write_meta,
    )
except ImportError:  # Direct execution from workflow/.
    from plan_store import (
        META_CORE_KEYS,
        PlanInputs,
        current_branch,
        implementation_log_path_for_plan,
        is_valid_ticket,
        merge_implementation_log,
        migrate_meta_extras_to_implementation_log,
        plan_context_from_path,
        plan_dir_for,
        plan_paths,
        read_implementation_log,
        read_meta,
        resolve_plan_inputs,
        resolve_ticket,
        ticket_from_plan_path,
        workflow_home,
        write_meta,
    )


class TicketTests(unittest.TestCase):
    def test_is_valid_ticket(self) -> None:
        self.assertTrue(is_valid_ticket("LOAN-12345"))
        self.assertFalse(is_valid_ticket("loan-12345"))
        self.assertFalse(is_valid_ticket("LOAN"))

    def test_resolve_ticket_prefers_explicit(self) -> None:
        self.assertEqual(resolve_ticket("LOAN-1", ["LOAN-2"]), "LOAN-1")

    def test_resolve_ticket_does_not_fall_back_on_invalid_explicit(self) -> None:
        self.assertEqual(resolve_ticket("nope", ["see LOAN-77 in notes"]), "nope")


class CurrentBranchTests(unittest.TestCase):
    def test_credential_prefixes_are_stripped_from_the_git_subprocess(self) -> None:
        # write_meta and resolve_ticket's branch fallback both call this; git
        # has no legitimate use for either harness's credentials, and
        # subprocess.run would otherwise pass through the whole environment.
        with (
            patch.dict(
                os.environ,
                {
                    "LITELLM_VIRTUAL_KEY": "sk-litellm-secret",
                    "PI_WRITE_MODEL": "litellm-claude-sonnet",
                    "CLAUDE_WRITE_MODEL": "sonnet",
                    "ANTHROPIC_API_KEY": "sk-ant-personal",
                    "PATH": os.environ.get("PATH", ""),
                },
            ),
            patch("plan_store.subprocess.run") as run,
        ):
            run.return_value.stdout = "main"
            current_branch()
        env = run.call_args.kwargs["env"]
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual(env["PATH"], os.environ["PATH"])


class PlanPathsTests(unittest.TestCase):
    def test_every_artifact_sits_under_the_ticket_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                paths = plan_paths("LOAN-710")
        plan_dir = (Path(tmp) / "plans" / "LOAN-710").resolve()
        self.assertEqual(paths.plan_dir, plan_dir)
        self.assertEqual(paths.plan, plan_dir / "plan.md")
        self.assertEqual(paths.plan_html, plan_dir / "plan.html")
        self.assertEqual(paths.approved, plan_dir / ".approved")
        self.assertEqual(paths.meta, plan_dir / "meta.json")
        self.assertEqual(paths.implementation_log, plan_dir / "implementation-log.json")
        self.assertEqual(paths.store, "shared")

    def test_template_values_are_the_camel_case_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                values = plan_paths("LOAN-711").as_template_values()
        self.assertEqual(
            set(values),
            {
                "ticketId", "planDir", "planPath", "planHtmlPath", "approvedPath",
                "metaPath", "implementationLogPath", "repoRoot", "workflowHome", "store",
            },
        )
        self.assertEqual(values["ticketId"], "LOAN-711")
        self.assertTrue(values["approvedPath"].endswith("/LOAN-711/.approved"))
        self.assertTrue(all(isinstance(v, str) for v in values.values()))

    def test_write_meta_then_read_meta_round_trips_core_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                write_meta("LOAN-712")
                paths = plan_paths("LOAN-712")
                meta = read_meta(paths.meta)
        self.assertEqual(meta["ticketId"], "LOAN-712")
        self.assertEqual(meta["repoRoot"], str(paths.repo_root))
        self.assertLessEqual(set(meta), META_CORE_KEYS)

    def test_read_meta_reports_missing_and_malformed_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "meta.json"
            with self.assertRaisesRegex(SystemExit, "not found"):
                read_meta(missing)
            missing.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "expected an object"):
                read_meta(missing)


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

    def test_invalid_explicit_ticket(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            resolve_plan_inputs(explicit_ticket="not-a-ticket", positional=[])
        self.assertIn("not a valid ticket id", str(ctx.exception))


class SharedWorkflowTests(unittest.TestCase):
    def test_plan_path_uses_shared_workflow_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}):
                self.assertEqual(workflow_home(), Path(tmp))
                self.assertEqual(plan_dir_for("LOAN-700"), Path(tmp) / "plans" / "LOAN-700")


class ImplementationLogTests(unittest.TestCase):
    def setUp(self) -> None:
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


if __name__ == "__main__":
    unittest.main()
