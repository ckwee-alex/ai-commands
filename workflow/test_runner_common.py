#!/usr/bin/env python3
"""Tests for the harness-neutral runner plumbing."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from runner_common import (
    EXIT_ORCA_DOWN,
    build_parser,
    existing_plan,
    resolve_plan_request,
    spawn_handoff,
    write_prompt_values,
    write_user_prompt,
)


def _handlers() -> dict[str, object]:
    return {
        name: (lambda args, name=name: 0)
        for name in ("plan", "write", "review", "handoff", "status", "patch-log")
    }


class ExistingPlanTests(unittest.TestCase):
    def test_returns_resolved_path_for_a_real_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.md"
            plan.write_text("# plan\n", encoding="utf-8")
            self.assertEqual(existing_plan(str(plan)), plan.resolve())

    def test_missing_plan_fails_with_the_path(self) -> None:
        with self.assertRaisesRegex(SystemExit, "Plan not found: /no/such/plan.md"):
            existing_plan("/no/such/plan.md")


class WritePromptValuesTests(unittest.TestCase):
    def test_without_plan_leaves_paths_empty_and_no_ticket(self) -> None:
        values, ticket = write_prompt_values(
            None, ["do it"], patch_log_command=lambda path: f"patch {path!r}"
        )
        self.assertIsNone(ticket)
        self.assertEqual(values["planPath"], "")
        self.assertEqual(values["userRequest"], "do it")
        self.assertEqual(values["patchLogCommand"], "patch ''")
        self.assertEqual(write_user_prompt(ticket), "Implement the request according to the workflow instructions.")

    def test_with_plan_fills_every_plan_store_path_and_the_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-777" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# plan\n", encoding="utf-8")
            values, ticket = write_prompt_values(
                str(plan), [], patch_log_command=lambda path: f"patch {path}"
            )
        resolved = plan.resolve()
        self.assertEqual(ticket, "LOAN-777")
        self.assertEqual(values["planPath"], str(resolved))
        self.assertEqual(values["planDir"], str(resolved.parent))
        self.assertEqual(values["implementationLogPath"], str(resolved.parent / "implementation-log.json"))
        self.assertEqual(values["metaPath"], str(resolved.parent / "meta.json"))
        self.assertEqual(values["userRequest"], f"Implement the approved plan at {resolved}.")
        self.assertEqual(values["patchLogCommand"], f"patch {resolved}")
        self.assertNotIn("ticketId", values, "ticketId is not a template variable")
        self.assertEqual(write_user_prompt(ticket), "Implement LOAN-777 according to the workflow instructions.")


class ResolvePlanRequestTests(unittest.TestCase):
    def test_invalid_ticket_becomes_a_clean_exit(self) -> None:
        args = argparse.Namespace(ticket="nope", prompts=[], prompt_options=[], prompt_file=None)
        with patch("runner_common.read_stdin", return_value=None):
            with self.assertRaisesRegex(SystemExit, "not a valid ticket id"):
                resolve_plan_request(args)

    def test_inferred_ticket_is_announced(self) -> None:
        args = argparse.Namespace(
            ticket=None,
            prompts=["https://moneylion.atlassian.net/browse/LOAN-401 notes"],
            prompt_options=[],
            prompt_file=None,
        )
        stdout = StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}),
                patch("runner_common.read_stdin", return_value=None),
                redirect_stdout(stdout),
            ):
                request = resolve_plan_request(args)
        self.assertEqual(request.ticket, "LOAN-401")
        self.assertIn("Resolved ticket ID: LOAN-401", stdout.getvalue())
        self.assertEqual(
            request.approved, (Path(tmp) / "plans" / "LOAN-401" / ".approved").resolve()
        )


class SpawnHandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        self.repo = home / "repo"
        self.repo.mkdir()
        plan_dir = home / "plans" / "LOAN-778"
        plan_dir.mkdir(parents=True)
        self.plan = plan_dir / "plan.md"
        self.plan.write_text("# approved\n", encoding="utf-8")
        (plan_dir / ".approved").touch()
        (plan_dir / "meta.json").write_text(
            json.dumps({"ticketId": "LOAN-778", "repoRoot": str(self.repo), "branch": "main"}),
            encoding="utf-8",
        )
        self.env = patch.dict(os.environ, {"AI_WORKFLOW_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_uses_the_writer_the_caller_pinned(self) -> None:
        ok = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        with patch("runner_common.run_orca", side_effect=[ok, ok]) as run_orca:
            self.assertEqual(spawn_handoff("LOAN-778", write_command="any-write"), 0)
        create_args = run_orca.call_args_list[1].args[0]
        self.assertEqual(create_args[create_args.index("--title") + 1], "any-write: LOAN-778")
        self.assertTrue(create_args[create_args.index("--command") + 1].startswith("any-write --plan "))

    def test_orca_down_prints_the_manual_command_and_exits_3(self) -> None:
        down = subprocess.CompletedProcess([], 1, stdout="", stderr="no orca")
        stdout = StringIO()
        with patch("runner_common.run_orca", return_value=down), redirect_stdout(stdout):
            self.assertEqual(spawn_handoff("LOAN-778", write_command="any-write"), EXIT_ORCA_DOWN)
        self.assertIn(f"any-write --plan '{self.plan.resolve()}'", stdout.getvalue())


class BuildParserTests(unittest.TestCase):
    def test_every_subcommand_is_wired_and_none_takes_a_runner(self) -> None:
        handlers = _handlers()
        root = build_parser("x-commands", handlers)  # type: ignore[arg-type]
        for argv, name in (
            (["plan", "--ticket", "LOAN-1"], "plan"),
            (["write", "--plan", "p"], "write"),
            (["review"], "review"),
            (["handoff"], "handoff"),
            (["status", "LOAN-1", "--json"], "status"),
            (["patch-log", "--plan", "p", "--json", "{}"], "patch-log"),
        ):
            with self.subTest(command=name):
                args = root.parse_args(argv)
                self.assertIs(args.run, handlers[name])
                self.assertFalse(hasattr(args, "runner"))

    def test_dash_prefixed_prompt_via_explicit_option(self) -> None:
        root = build_parser("x-commands", _handlers())  # type: ignore[arg-type]
        args = root.parse_args(["plan", "--ticket", "LOAN-1", "--prompt=-starts-with-dash"])
        self.assertEqual(args.prompt_options, ["-starts-with-dash"])


if __name__ == "__main__":
    unittest.main()
