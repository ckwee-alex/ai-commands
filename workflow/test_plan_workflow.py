#!/usr/bin/env python3.15
"""Tests for plan and write phases, status, and Orca handoff."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from plan_workflow import (
    EXIT_ORCA_DOWN,
    PhaseInvocation,
    existing_plan,
    patch_log,
    plan_phase,
    resolve_plan_request,
    run_orca,
    spawn_handoff,
    status,
    validate_ticket,
    write_phase,
)
from testing import approved_plan

WORKFLOW_HOME = Path(__file__).resolve().parent
RUNNER_SCRIPT = WORKFLOW_HOME.parent / "claude-commands" / "claude_runner.py"


class ExistingPlanTests(unittest.TestCase):
    def test_returns_resolved_path_for_a_real_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.md"
            plan.write_text("# plan\n", encoding="utf-8")
            self.assertEqual(existing_plan(str(plan)), plan.resolve())

    def test_missing_plan_fails_with_the_path(self) -> None:
        with self.assertRaisesRegex(SystemExit, "Plan not found: /no/such/plan.md"):
            existing_plan("/no/such/plan.md")


class TicketValidationTests(unittest.TestCase):
    def test_validate_ticket_rejects_missing(self) -> None:
        with self.assertRaises(SystemExit):
            validate_ticket(None)

    def test_validate_ticket_rejects_malformed(self) -> None:
        with self.assertRaisesRegex(SystemExit, "Invalid ticket ID"):
            validate_ticket("loan-1")

    def test_validate_ticket_returns_valid(self) -> None:
        self.assertEqual(validate_ticket("LOAN-1"), "LOAN-1")


class ResolvePlanRequestTests(unittest.TestCase):
    def test_invalid_ticket_becomes_a_clean_exit(self) -> None:
        args = argparse.Namespace(ticket="nope", prompts=[], prompt_options=[], prompt_file=None)
        with patch("plan_workflow.read_stdin", return_value=None):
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
                patch("plan_workflow.read_stdin", return_value=None),
                redirect_stdout(stdout),
            ):
                request = resolve_plan_request(args)
        self.assertEqual(request.paths.ticket, "LOAN-401")
        self.assertIn("Resolved ticket ID: LOAN-401", stdout.getvalue())
        self.assertEqual(
            request.paths.approved, (Path(tmp) / "plans" / "LOAN-401" / ".approved").resolve()
        )


class PhaseFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        # Templates come from the real workflow/ tree. The plan-phase tests below
        # redirect the plan store to the temp dir by patching plan_store.workflow_home
        # (prompt_render binds its own copy, so templates still resolve).
        self.env = patch.dict(os.environ, {"AI_WORKFLOW_HOME": str(WORKFLOW_HOME)})
        self.env.start()
        self.invocations: list[PhaseInvocation] = []

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def _run_phase(self, invocation: PhaseInvocation) -> int:
        self.invocations.append(invocation)
        return 0

    def test_write_phase_with_plan_renders_paths_and_logs_beside_plan(self) -> None:
        plan = approved_plan(self.home, "LOAN-500", repo=Path.cwd()).resolve()
        args = argparse.Namespace(prompts=[], prompt_options=[], prompt_file=None, plan=str(plan))
        with patch("plan_workflow.read_stdin", return_value=None):
            code = write_phase(args, commands_home=self.home, run_phase=self._run_phase)
        self.assertEqual(code, 0)
        [invocation] = self.invocations
        self.assertEqual(invocation.phase, "write")
        prompt = invocation.user_prompt
        self.assertTrue(prompt.startswith("Implement LOAN-500 according to the workflow instructions."))
        self.assertIn(f"Plan path: {plan}", prompt)
        self.assertIn(f"Plan directory: {plan.parent}", prompt)
        self.assertIn(f"Implementation log: {plan.parent / 'implementation-log.json'}", prompt)
        self.assertIn(f"Lifecycle metadata: {plan.parent / 'meta.json'}", prompt)
        self.assertIn(f"User request: Implement the approved plan at {plan}.", prompt)
        label = "- Patch-log command: "
        command = next(
            line.removeprefix(label) for line in prompt.splitlines() if line.startswith(label)
        )
        self.assertEqual(
            shlex.split(command),
            [
                sys.executable, str(self.home / "claude_runner.py"), "patch-log",
                "--plan", str(plan), "--json", '{"step":"status"}',
            ],
        )
        self.assertEqual(invocation.plan_dir, plan.parent)
        self.assertEqual(invocation.log_path.parent, plan.parent)
        self.assertTrue(invocation.log_path.name.startswith("claude-write-"))

    def test_write_phase_rejects_an_unapproved_plan(self) -> None:
        plan = approved_plan(self.home, "LOAN-500", repo=Path.cwd())
        (plan.parent / ".approved").unlink()
        with self.assertRaisesRegex(SystemExit, "Plan is not approved"):
            write_phase(argparse.Namespace(plan=str(plan)), commands_home=self.home, run_phase=self._run_phase)
        self.assertEqual(self.invocations, [])

    def test_write_phase_rejects_a_draft_beside_an_approved_plan(self) -> None:
        plan = approved_plan(self.home, "LOAN-500", repo=Path.cwd())
        draft = plan.with_name("draft.md")
        draft.write_text("# Draft", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "Select plan.md"):
            write_phase(argparse.Namespace(plan=str(draft)), commands_home=self.home, run_phase=self._run_phase)
        self.assertEqual(self.invocations, [])

    def test_write_phase_rejects_a_different_repository(self) -> None:
        plan = approved_plan(self.home, "LOAN-500", repo=self.home)
        with self.assertRaisesRegex(SystemExit, "Run this command from the plan repository"):
            write_phase(argparse.Namespace(plan=str(plan)), commands_home=self.home, run_phase=self._run_phase)
        self.assertEqual(self.invocations, [])

    def test_write_phase_without_plan_logs_under_commands_home(self) -> None:
        args = argparse.Namespace(prompts=["build"], prompt_options=[], prompt_file=None, plan=None)
        with patch("plan_workflow.read_stdin", return_value=None):
            write_phase(args, commands_home=self.home, run_phase=self._run_phase)
        [invocation] = self.invocations
        self.assertEqual(invocation.phase, "write")
        self.assertIsNone(invocation.plan_dir)
        self.assertEqual(invocation.log_path.parent, self.home / "logs")
        self.assertIn("User request: build", invocation.user_prompt)
        self.assertNotIn("Patch-log command", invocation.user_prompt)
        self.assertTrue(
            invocation.user_prompt.startswith(
                "Implement the request according to the workflow instructions."
            )
        )

    def test_plan_phase_writes_meta_renders_pinned_handoff_and_awaits_approval(self) -> None:
        args = argparse.Namespace(
            ticket="LOAN-501", prompts=["plan it"], prompt_options=[], prompt_file=None,
            no_handoff=False, replan=False,
        )
        stdout = StringIO()
        with (
            patch("plan_store.workflow_home", return_value=self.home),
            patch("plan_workflow.load_system_prompt", return_value="RENDERED") as load,
            patch("plan_workflow.read_stdin", return_value=None),
            patch("plan_workflow.spawn_handoff") as handoff,
            redirect_stdout(stdout),
        ):
            code = plan_phase(args, runner_script=RUNNER_SCRIPT, run_phase=self._run_phase)
        self.assertEqual(code, 0)
        directory = (self.home / "plans" / "LOAN-501").resolve()
        self.assertTrue((directory / "meta.json").is_file())
        handoff.assert_not_called()
        load.assert_called_once_with("plan")
        [invocation] = self.invocations
        self.assertEqual(invocation.system_prompt, "RENDERED")
        self.assertIn("Implementation launch: Automatic", invocation.user_prompt)
        self.assertIn("Fallback implementation command: claude-delegate LOAN-501", invocation.user_prompt)
        self.assertEqual(invocation.planning_ticket, "LOAN-501")
        self.assertIn(f"Report stylesheet: {self.home / 'report-style.css'}", invocation.user_prompt)
        self.assertEqual(invocation.phase, "plan")
        self.assertEqual(invocation.plan_dir, directory)
        self.assertEqual(invocation.log_path.parent, directory)
        self.assertTrue(invocation.log_path.name.startswith("claude-plan-"))
        self.assertIn("Awaiting approval marker", stdout.getvalue())

    def test_plan_phase_with_existing_approval_hands_off_without_running(self) -> None:
        approved_plan(self.home, "LOAN-502", repo=self.home)
        args = argparse.Namespace(
            ticket="LOAN-502", prompts=[], prompt_options=[], prompt_file=None,
            no_handoff=False, replan=False,
        )
        with (
            patch("plan_store.workflow_home", return_value=self.home),
            patch("plan_workflow.read_stdin", return_value=None),
            patch("plan_workflow.spawn_handoff", return_value=7) as handoff,
            redirect_stdout(StringIO()),
        ):
            code = plan_phase(args, runner_script=RUNNER_SCRIPT, run_phase=self._run_phase)
        self.assertEqual(code, 7)
        handoff.assert_called_once_with("LOAN-502", runner_script=RUNNER_SCRIPT)
        self.assertEqual(self.invocations, [])

    def test_approval_without_a_plan_fails_even_when_handoff_is_disabled(self) -> None:
        plan = approved_plan(self.home, "LOAN-502", repo=self.home)
        plan.unlink()
        args = argparse.Namespace(
            ticket="LOAN-502", prompts=[], prompt_options=[], prompt_file=None,
            no_handoff=True, replan=False,
        )
        with (
            patch("plan_store.workflow_home", return_value=self.home),
            patch("plan_workflow.read_stdin", return_value=None),
            self.assertRaisesRegex(SystemExit, "Plan not found"),
        ):
            plan_phase(args, runner_script=RUNNER_SCRIPT, run_phase=self._run_phase)
        self.assertEqual(self.invocations, [])

    def test_planner_exit_starts_implementation_once_after_approval(self) -> None:
        for no_handoff, exit_code, starts_implementation in (
            (False, 0, True),
            (True, 0, False),
            (False, 143, False),
        ):
            with self.subTest(no_handoff=no_handoff, exit_code=exit_code):
                args = argparse.Namespace(
                    ticket="LOAN-503", prompts=[], prompt_options=[], prompt_file=None,
                    no_handoff=no_handoff, replan=True,
                )

                def approve(invocation: PhaseInvocation) -> int:
                    self.assertEqual(invocation.planning_ticket, args.ticket)
                    mode = "Manual" if no_handoff else "Automatic"
                    label = "Manual" if no_handoff else "Fallback"
                    self.assertIn(f"Implementation launch: {mode}", invocation.user_prompt)
                    self.assertIn(f"{label} implementation command: claude-delegate LOAN-503", invocation.user_prompt)
                    approved_plan(self.home, args.ticket, repo=Path.cwd())
                    handoff.assert_not_called()
                    return exit_code

                with (
                    patch("plan_store.workflow_home", return_value=self.home),
                    patch("plan_workflow.read_stdin", return_value=None),
                    patch("plan_workflow.spawn_handoff", return_value=0) as handoff,
                ):
                    self.assertEqual(plan_phase(args, runner_script=RUNNER_SCRIPT, run_phase=approve), exit_code)
                if starts_implementation:
                    handoff.assert_called_once_with("LOAN-503", runner_script=RUNNER_SCRIPT)
                else:
                    handoff.assert_not_called()


class RunOrcaTests(unittest.TestCase):
    def test_credential_prefixes_are_stripped_from_the_orca_subprocess(self) -> None:
        with (
            patch.dict(
                os.environ,
                {
                    "CLAUDE_WRITE_MODEL": "sonnet",
                    "ANTHROPIC_API_KEY": "sk-ant-personal",
                    "LITELLM_API_KEY": "placeholder",
                    "PI_WRITE_MODEL": "placeholder",
                    "PATH": os.environ.get("PATH", ""),
                },
            ),
            patch("plan_workflow.subprocess.run") as run,
        ):
            run_orca(["status", "--json"])
        env = run.call_args.kwargs["env"]
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("LITELLM_API_KEY", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertEqual(env["PATH"], os.environ["PATH"])


class SpawnHandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        self.repo = home / "repo"
        self.repo.mkdir()
        self.plan = approved_plan(home, "LOAN-778", repo=self.repo)
        self.env = patch.dict(os.environ, {"AI_WORKFLOW_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_starts_claude_write(self) -> None:
        ok = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        with patch("plan_workflow.run_orca", side_effect=[ok, ok]) as run_orca:
            self.assertEqual(spawn_handoff("LOAN-778", runner_script=RUNNER_SCRIPT), 0)
        create_args = run_orca.call_args_list[1].args[0]
        self.assertEqual(create_args[create_args.index("--title") + 1], "claude-write: LOAN-778")
        command = shlex.split(create_args[create_args.index("--command") + 1])
        self.assertEqual(command[0], "env")
        self.assertEqual(command[-5:], [sys.executable, str(RUNNER_SCRIPT), "write", "--plan", str(self.plan.resolve())])

    def test_orca_down_prints_the_manual_command_and_exits_3(self) -> None:
        down = subprocess.CompletedProcess([], 1, stdout="", stderr="no orca")
        stdout = StringIO()
        with patch("plan_workflow.run_orca", return_value=down), redirect_stdout(stdout):
            self.assertEqual(spawn_handoff("LOAN-778", runner_script=RUNNER_SCRIPT), EXIT_ORCA_DOWN)
        self.assertIn(shlex.join([sys.executable, str(RUNNER_SCRIPT), "write", "--plan", str(self.plan.resolve())]), stdout.getvalue())

    def test_orca_down_manual_command_is_shell_safe_for_paths_with_apostrophes(self) -> None:
        odd_home = Path(self.tmp.name) / "o'clock"
        odd_repo = odd_home / "repo"
        odd_repo.mkdir(parents=True)
        plan = approved_plan(odd_home, "LOAN-779", repo=odd_repo)
        down = subprocess.CompletedProcess([], 1, stdout="", stderr="no orca")
        stdout = StringIO()
        with (
            patch.dict(os.environ, {"AI_WORKFLOW_HOME": str(odd_home)}),
            patch("plan_workflow.run_orca", return_value=down),
            redirect_stdout(stdout),
        ):
            self.assertEqual(spawn_handoff("LOAN-779", runner_script=RUNNER_SCRIPT), EXIT_ORCA_DOWN)
        printed = stdout.getvalue()
        self.assertIn(shlex.join([sys.executable, str(RUNNER_SCRIPT), "write", "--plan", str(plan.resolve())]), printed)
        # The printed command must be valid shell syntax despite the apostrophe in the path.
        self.assertEqual(shlex.split(printed.splitlines()[-1])[-1], str(plan.resolve()))


class StatusTests(unittest.TestCase):
    def test_status_json_lists_claude_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            approved_plan(home, "LOAN-779", repo=home)
            plan_dir = home / "plans" / "LOAN-779"
            (plan_dir / "claude-write-1.log").touch()
            (plan_dir / "other.log").touch()
            stdout = StringIO()
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}), redirect_stdout(stdout):
                code = status(argparse.Namespace(ticket="LOAN-779", json=True))
            payload = json.loads(stdout.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(payload["approved"])
        self.assertEqual(payload["branch"], "main")
        self.assertEqual([Path(p).name for p in payload["logs"]], ["claude-write-1.log"])


class ImplementationLogTests(unittest.TestCase):
    def test_patch_log_merges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_dir = Path(tmp) / "plans" / "LOAN-900"
            plan_dir.mkdir(parents=True)
            plan_path = plan_dir / "plan.md"
            plan_path.write_text("# plan\n", encoding="utf-8")
            args = argparse.Namespace(
                plan=str(plan_path),
                json='{"step1Status":"open","pr1":"https://example.com/pr/1"}',
            )
            with redirect_stdout(StringIO()):
                self.assertEqual(patch_log(args), 0)
                args.json = '{"step1Status":"merged"}'
                patch_log(args)
            payload = json.loads((plan_dir / "implementation-log.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["step1Status"], "merged")
        self.assertEqual(payload["pr1"], "https://example.com/pr/1")

    def test_patch_log_rejects_non_object_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.md"
            plan_path.write_text("# plan\n", encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "must contain an object"):
                patch_log(argparse.Namespace(plan=str(plan_path), json="[1]"))


if __name__ == "__main__":
    unittest.main()
