#!/usr/bin/env python3
"""Tests for the harness-neutral runner plumbing."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from runner_common import (
    EXIT_ORCA_DOWN,
    Adapter,
    PhaseInvocation,
    build_parser,
    command_log_path,
    debug_argv,
    existing_plan,
    patch_log,
    plan_phase,
    positional_prompts,
    resolve_commands_home,
    resolve_plan_request,
    review_phase,
    run_orca,
    run_streamed,
    spawn_handoff,
    status,
    stream_mode,
    validate_ticket,
    write_context,
    write_phase,
    write_user_prompt,
)
from testing import approved_plan

WORKFLOW_HOME = Path(__file__).resolve().parent


def _handlers() -> dict[str, object]:
    return {
        name: (lambda args, name=name: 0)
        for name in ("plan", "write", "review", "handoff", "status", "patch-log")
    }


def _adapter(log_root: Path) -> Adapter:
    return Adapter(
        name="x",
        label="X Harness",
        log_root=log_root,
        patch_log_command=lambda path: f"patch {path}",
        review_evidence="EVIDENCE SENTENCE",
    )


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


class RunnerValueHelperTests(unittest.TestCase):
    """The runner reads its own env var; these helpers only see the value."""

    def test_commands_home_uses_configured_value_or_default(self) -> None:
        self.assertEqual(resolve_commands_home(" /x/home ", "pi-commands"), Path("/x/home"))
        self.assertEqual(
            resolve_commands_home("", "pi-commands"),
            Path.home() / "Documents" / "ai-commands" / "pi-commands",
        )

    def test_stream_mode_is_forced_by_truthy_value_or_non_tty(self) -> None:
        with patch("runner_common.sys.stdout") as stdout:
            stdout.isatty.return_value = True
            self.assertTrue(stream_mode("1"))
            self.assertTrue(stream_mode(" TRUE "))
            self.assertFalse(stream_mode(""))
            self.assertFalse(stream_mode("0"))
            stdout.isatty.return_value = False
            self.assertTrue(stream_mode(""))

    def test_debug_argv_redacts_the_system_prompt_only_when_enabled(self) -> None:
        command = ["pi", "--append-system-prompt", "SECRET PROMPT", "user text"]
        stderr = StringIO()
        with redirect_stderr(stderr):
            debug_argv(command, enabled=False)
        self.assertEqual(stderr.getvalue(), "")
        with redirect_stderr(stderr):
            debug_argv(command, enabled=True)
        self.assertIn("<system-prompt:13-chars>", stderr.getvalue())
        self.assertNotIn("SECRET PROMPT", stderr.getvalue())
        self.assertIn("'user text'", stderr.getvalue())

    def test_command_log_path_prefers_plan_dir_over_adapter_log_root(self) -> None:
        adapter = _adapter(Path("/logs"))
        beside_plan = command_log_path(adapter, "plan", Path("/plans/LOAN-1"))
        self.assertEqual(beside_plan.parent, Path("/plans/LOAN-1"))
        self.assertTrue(beside_plan.name.startswith("x-plan-"))
        self.assertEqual(command_log_path(adapter, "write", None).parent, Path("/logs"))


class WriteContextTests(unittest.TestCase):
    def test_without_plan_leaves_paths_empty_and_no_ticket(self) -> None:
        context = write_context(None, ["do it"], patch_log_command=lambda path: f"patch {path!r}")
        self.assertIsNone(context.ticket)
        self.assertIsNone(context.plan_dir)
        self.assertEqual(context.values["planPath"], "")
        self.assertEqual(context.values["userRequest"], "do it")
        self.assertEqual(context.values["patchLogCommand"], "patch ''")
        self.assertEqual(
            write_user_prompt(context.ticket),
            "Implement the request according to the workflow instructions.",
        )

    def test_with_plan_fills_every_plan_store_path_and_the_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-777" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# plan\n", encoding="utf-8")
            context = write_context(str(plan), [], patch_log_command=lambda path: f"patch {path}")
        resolved = plan.resolve()
        values = context.values
        self.assertEqual(context.ticket, "LOAN-777")
        self.assertEqual(context.plan_dir, resolved.parent)
        self.assertEqual(values["planPath"], str(resolved))
        self.assertEqual(values["planDir"], str(resolved.parent))
        self.assertEqual(values["implementationLogPath"], str(resolved.parent / "implementation-log.json"))
        self.assertEqual(values["metaPath"], str(resolved.parent / "meta.json"))
        self.assertEqual(values["userRequest"], f"Implement the approved plan at {resolved}.")
        self.assertEqual(values["patchLogCommand"], f"patch {resolved}")
        self.assertNotIn("ticketId", values, "ticketId is not a template variable")
        self.assertEqual(
            write_user_prompt(context.ticket),
            "Implement LOAN-777 according to the workflow instructions.",
        )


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
            request.paths.approved, (Path(tmp) / "plans" / "LOAN-401" / ".approved").resolve()
        )


class PhaseFlowTests(unittest.TestCase):
    """The shared flows render the shared templates and hand the runner one invocation."""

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

    def test_review_phase_renders_the_adapters_evidence_sentence_and_logs_beside_plan(self) -> None:
        plan = approved_plan(self.home, "LOAN-500", repo=self.home)
        args = argparse.Namespace(prompts=["look"], prompt_options=[], prompt_file=None, plan=str(plan))
        with patch("runner_common.read_stdin", return_value=None):
            code = review_phase(args, _adapter(self.home / "logs"), run_phase=self._run_phase)
        self.assertEqual(code, 0)
        [invocation] = self.invocations
        self.assertEqual(invocation.phase, "review")
        self.assertNotIn("{{", invocation.system_prompt)
        self.assertIn("EVIDENCE SENTENCE", invocation.user_prompt)
        self.assertNotIn("{{", invocation.user_prompt)
        self.assertEqual(invocation.plan_dir, plan.parent.resolve())
        self.assertEqual(invocation.log_path.parent, plan.parent.resolve())
        self.assertTrue(invocation.log_path.name.startswith("x-review-"))

    def test_write_phase_without_plan_logs_under_the_adapter_root(self) -> None:
        args = argparse.Namespace(prompts=["build"], prompt_options=[], prompt_file=None, plan=None)
        with patch("runner_common.read_stdin", return_value=None):
            write_phase(args, _adapter(self.home / "logs"), run_phase=self._run_phase)
        [invocation] = self.invocations
        self.assertEqual(invocation.phase, "write")
        self.assertIsNone(invocation.plan_dir)
        self.assertEqual(invocation.log_path.parent, self.home / "logs")
        self.assertIn("patch ", invocation.user_prompt)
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
            patch("runner_common.load_system_prompt", return_value="RENDERED") as load,
            patch("runner_common.read_stdin", return_value=None),
            redirect_stdout(stdout),
        ):
            code = plan_phase(
                args,
                _adapter(self.home / "logs"),
                run_phase=self._run_phase,
                handoff=lambda ticket: self.fail("must not hand off an unapproved plan"),
            )
        self.assertEqual(code, 0)
        self.assertTrue((self.home / "plans" / "LOAN-501" / "meta.json").is_file())
        load.assert_called_once_with("plan")
        [invocation] = self.invocations
        self.assertEqual(invocation.system_prompt, "RENDERED")
        self.assertIn("Handoff command: x-handoff LOAN-501", invocation.user_prompt)
        [invocation] = self.invocations
        self.assertEqual(invocation.phase, "plan")
        self.assertEqual(invocation.plan_dir, (self.home / "plans" / "LOAN-501").resolve())
        self.assertIn("Awaiting approval marker", stdout.getvalue())

    def test_plan_phase_with_existing_approval_hands_off_without_running(self) -> None:
        approved_plan(self.home, "LOAN-502", repo=self.home)
        args = argparse.Namespace(
            ticket="LOAN-502", prompts=[], prompt_options=[], prompt_file=None,
            no_handoff=False, replan=False,
        )
        handed_off: list[str] = []
        with (
            patch("plan_store.workflow_home", return_value=self.home),
            patch("runner_common.read_stdin", return_value=None),
            redirect_stdout(StringIO()),
        ):
            code = plan_phase(
                args,
                _adapter(self.home / "logs"),
                run_phase=self._run_phase,
                handoff=lambda ticket: handed_off.append(ticket) or 7,
            )
        self.assertEqual(code, 7)
        self.assertEqual(handed_off, ["LOAN-502"])
        self.assertEqual(self.invocations, [])


class RunOrcaTests(unittest.TestCase):
    def test_credential_prefixes_are_stripped_from_the_orca_subprocess(self) -> None:
        # Orca is a generic terminal launcher, not a harness — it must not inherit
        # either adapter's credentials just because subprocess.run() would
        # otherwise pass through the whole calling process's environment.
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
            patch("runner_common.subprocess.run") as run,
        ):
            run_orca(["status", "--json"])
        env = run.call_args.kwargs["env"]
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual(env["PATH"], os.environ["PATH"])


class RunStreamedTests(unittest.TestCase):
    @staticmethod
    def _assert_dead_within(pid: int, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def test_child_and_its_own_spawned_descendant_are_killed_when_rendering_raises(
        self,
    ) -> None:
        # A raise while handling a stream event must not leave an unsandboxed
        # plan/write child — or a tool subprocess that child already spawned —
        # running unattended after run_streamed exits.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-agent.py"
            grandchild_script = Path(tmp) / "fake-tool.py"
            pid_file = Path(tmp) / "child.pid"
            grandchild_pid_file = Path(tmp) / "grandchild.pid"
            grandchild_script.write_text(
                "import os, time\n"
                f"open({str(grandchild_pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            script.write_text(
                "import json, os, subprocess, sys, time\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                f"grandchild = subprocess.Popen([sys.executable, {str(grandchild_script)!r}])\n"
                # Wait for the grandchild to actually start (write its own pid
                # file) before signalling readiness, so the test's kill races
                # the grandchild being alive, not still starting up.
                f"while not os.path.exists({str(grandchild_pid_file)!r}): time.sleep(0.02)\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n"
                "grandchild.wait()\n",
                encoding="utf-8",
            )

            def boom(event: object, state: dict[str, bool], log: object) -> None:
                raise RuntimeError("boom")

            with self.assertRaisesRegex(RuntimeError, "boom"):
                run_streamed(
                    [sys.executable, str(script)],
                    dict(os.environ),
                    harness_label="Fake",
                    log_path=None,
                    render_event=boom,
                )

            grandchild_deadline = time.monotonic() + 5
            while not grandchild_pid_file.exists() and time.monotonic() < grandchild_deadline:
                time.sleep(0.05)
            child_pid = int(pid_file.read_text(encoding="utf-8"))
            grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(child_pid, 5), "child process was not terminated"
            )
            self.assertTrue(
                self._assert_dead_within(grandchild_pid, 5),
                "grandchild spawned by the child was not terminated",
            )

    def test_grandchild_that_ignores_sigterm_is_still_killed_after_leader_exits(
        self,
    ) -> None:
        # The leader can exit on SIGTERM well before its own grandchild does
        # (or the grandchild can ignore SIGTERM outright). wait() succeeding
        # only confirms the leader is gone, so the cleanup must SIGKILL the
        # group again afterward to reach a straggler like this one.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-agent.py"
            grandchild_script = Path(tmp) / "fake-tool.py"
            pid_file = Path(tmp) / "child.pid"
            grandchild_pid_file = Path(tmp) / "grandchild.pid"
            grandchild_script.write_text(
                "import os, signal, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                f"open({str(grandchild_pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            script.write_text(
                "import json, os, subprocess, sys, time\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                f"subprocess.Popen([sys.executable, {str(grandchild_script)!r}])\n"
                f"while not os.path.exists({str(grandchild_pid_file)!r}): time.sleep(0.02)\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n"
                # Unlike the sibling test, the leader does not wait on its
                # grandchild — it exits on SIGTERM promptly by default.
                "time.sleep(30)\n",
                encoding="utf-8",
            )

            def boom(event: object, state: dict[str, bool], log: object) -> None:
                raise RuntimeError("boom")

            with self.assertRaisesRegex(RuntimeError, "boom"):
                run_streamed(
                    [sys.executable, str(script)],
                    dict(os.environ),
                    harness_label="Fake",
                    log_path=None,
                    render_event=boom,
                )

            grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(grandchild_pid, 5),
                "grandchild that ignored SIGTERM was not killed after the leader exited",
            )

    def test_sigterm_delivered_to_the_runner_is_routed_through_cleanup(self) -> None:
        # A signal has no Python exception to catch by default: SIGTERM/SIGHUP
        # kill the runner immediately, so the except-block cleanup would never
        # run and the unsandboxed agent (and its tools) would be orphaned.
        with tempfile.TemporaryDirectory() as tmp:
            grandchild_script = Path(tmp) / "fake-tool.py"
            agent_script = Path(tmp) / "fake-agent.py"
            harness_script = Path(tmp) / "harness.py"
            pid_file = Path(tmp) / "child.pid"
            grandchild_pid_file = Path(tmp) / "grandchild.pid"
            ready_file = Path(tmp) / "ready"

            grandchild_script.write_text(
                "import os, time\n"
                f"open({str(grandchild_pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            agent_script.write_text(
                "import json, os, subprocess, sys, time\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                f"subprocess.Popen([sys.executable, {str(grandchild_script)!r}])\n"
                f"while not os.path.exists({str(grandchild_pid_file)!r}): time.sleep(0.02)\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            harness_script.write_text(
                "import sys\n"
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
                "from runner_common import run_streamed\n"
                "def render_event(event, state, log):\n"
                f"    open({str(ready_file)!r}, 'w').write('1')\n"
                "run_streamed(\n"
                f"    [sys.executable, {str(agent_script)!r}], dict(__import__('os').environ),\n"
                "    harness_label='Fake', log_path=None, render_event=render_event,\n"
                ")\n",
                encoding="utf-8",
            )

            harness = subprocess.Popen([sys.executable, str(harness_script)])
            deadline = time.monotonic() + 5
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists(), "harness never reached the running agent")
            # The agent and its grandchild are up by the time the first event
            # (which requires the grandchild pid file to exist) was rendered.
            harness.send_signal(signal.SIGTERM)
            harness_code = harness.wait(timeout=5)
            self.assertEqual(
                harness_code, 128 + signal.SIGTERM, "SIGTERM did not exit via the cleanup path"
            )
            child_pid = int(pid_file.read_text(encoding="utf-8"))
            grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(child_pid, 5),
                "agent was not terminated after SIGTERM to the runner",
            )
            self.assertTrue(
                self._assert_dead_within(grandchild_pid, 5),
                "grandchild was not terminated after SIGTERM to the runner",
            )

    def test_a_second_sigterm_during_cleanup_does_not_abandon_the_sigkill_fallback(
        self,
    ) -> None:
        # An impatient double kill must not interrupt process.wait() while
        # cleanup from the first signal is already in flight — that would
        # abandon the SIGKILL fallback and leave a signal-ignoring agent alive.
        with tempfile.TemporaryDirectory() as tmp:
            agent_script = Path(tmp) / "fake-agent.py"
            harness_script = Path(tmp) / "harness.py"
            pid_file = Path(tmp) / "child.pid"
            ready_file = Path(tmp) / "ready"

            agent_script.write_text(
                "import json, os, signal, sys, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            harness_script.write_text(
                "import sys\n"
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
                "from runner_common import run_streamed\n"
                "def render_event(event, state, log):\n"
                f"    open({str(ready_file)!r}, 'w').write('1')\n"
                "run_streamed(\n"
                f"    [sys.executable, {str(agent_script)!r}], dict(__import__('os').environ),\n"
                "    harness_label='Fake', log_path=None, render_event=render_event,\n"
                ")\n",
                encoding="utf-8",
            )

            harness = subprocess.Popen([sys.executable, str(harness_script)])
            deadline = time.monotonic() + 5
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists(), "harness never reached the running agent")

            harness.send_signal(signal.SIGTERM)
            # Lands well inside the 5s bounded wait the first signal's cleanup
            # is running (the agent ignores SIGTERM, so that wait must time
            # out before the SIGKILL fallback fires).
            time.sleep(1.0)
            harness.send_signal(signal.SIGTERM)
            harness_code = harness.wait(timeout=10)
            self.assertEqual(harness_code, 128 + signal.SIGTERM)

            child_pid = int(pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(child_pid, 10),
                "agent survived: the second SIGTERM abandoned the SIGKILL fallback",
            )

    def test_stderr_drain_does_not_hang_when_a_descendant_inherits_the_pipe(self) -> None:
        # The agent can exit normally while a tool subprocess it spawned still
        # holds the inherited stderr pipe open (e.g. a background server it
        # launched). The drain thread's read() then never sees EOF on its own,
        # so a completed run must not hang waiting for that descendant to exit.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-agent.py"
            grandchild_script = Path(tmp) / "fake-tool.py"
            grandchild_pid_file = Path(tmp) / "grandchild.pid"
            grandchild_script.write_text(
                "import os, time\n"
                f"open({str(grandchild_pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            script.write_text(
                "import json, subprocess, sys\n"
                # Only stdout is redirected away for the descendant; its stderr
                # is left to inherit ours, exactly matching the reported repro.
                f"subprocess.Popen([sys.executable, {str(grandchild_script)!r}], stdout=subprocess.DEVNULL)\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n",
                encoding="utf-8",
            )

            def render_event(event: object, state: dict[str, bool], log: object) -> None:
                pass

            start = time.monotonic()
            code = run_streamed(
                [sys.executable, str(script)],
                dict(os.environ),
                harness_label="Fake",
                log_path=None,
                render_event=render_event,
            )
            elapsed = time.monotonic() - start
            self.assertEqual(code, 0)
            self.assertLess(
                elapsed, 15, "run_streamed hung waiting for a descendant to release the pipe"
            )
            grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(grandchild_pid, 5),
                "descendant holding the pipe was not cleaned up",
            )

    def test_stdout_drain_does_not_hang_when_a_descendant_inherits_the_pipe(self) -> None:
        # Same failure mode as the stderr case above, but for stdout: the main
        # thread's `for line in process.stdout` must not block forever on a
        # descendant that inherited that pipe and never closes it, once the
        # agent itself has already exited.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-agent.py"
            grandchild_script = Path(tmp) / "fake-tool.py"
            grandchild_pid_file = Path(tmp) / "grandchild.pid"
            grandchild_script.write_text(
                "import os, time\n"
                f"open({str(grandchild_pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            script.write_text(
                "import json, subprocess, sys\n"
                # Only stderr is redirected away for the descendant; its
                # stdout is left to inherit ours, matching the reported repro.
                f"subprocess.Popen([sys.executable, {str(grandchild_script)!r}], stderr=subprocess.DEVNULL)\n"
                "print(json.dumps({'type': 'session'}))\n"
                "sys.stdout.flush()\n",
                encoding="utf-8",
            )

            def render_event(event: object, state: dict[str, bool], log: object) -> None:
                pass

            start = time.monotonic()
            code = run_streamed(
                [sys.executable, str(script)],
                dict(os.environ),
                harness_label="Fake",
                log_path=None,
                render_event=render_event,
            )
            elapsed = time.monotonic() - start
            self.assertEqual(code, 0)
            self.assertLess(
                elapsed, 15, "run_streamed hung waiting for a descendant to release stdout"
            )
            grandchild_pid = int(grandchild_pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(grandchild_pid, 5),
                "descendant holding stdout was not cleaned up",
            )


class RunInteractiveTests(unittest.TestCase):
    @staticmethod
    def _assert_dead_within(pid: int, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def test_sigterm_delivered_to_the_runner_kills_the_interactive_child(self) -> None:
        # _run_interactive_process deliberately does not use start_new_session
        # (that broke Ctrl-C delivery to an interactive child in testing), so
        # it can only clean up the direct child pid on SIGTERM/SIGHUP — not a
        # process group. This confirms that direct-pid cleanup still happens.
        with tempfile.TemporaryDirectory() as tmp:
            agent_script = Path(tmp) / "fake-agent.py"
            harness_script = Path(tmp) / "harness.py"
            pid_file = Path(tmp) / "child.pid"
            ready_file = Path(tmp) / "ready"

            agent_script.write_text(
                "import os, time\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            harness_script.write_text(
                "import sys\n"
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
                "import runner_common\n"
                f"open({str(ready_file)!r}, 'w').write('1')\n"
                "runner_common._run_interactive_process(\n"
                f"    [sys.executable, {str(agent_script)!r}], dict(__import__('os').environ),\n"
                "    stdin=None,\n"
                ")\n",
                encoding="utf-8",
            )

            harness = subprocess.Popen([sys.executable, str(harness_script)])
            deadline = time.monotonic() + 5
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            pid_deadline = time.monotonic() + 5
            while not pid_file.exists() and time.monotonic() < pid_deadline:
                time.sleep(0.02)
            self.assertTrue(pid_file.exists(), "harness never started the interactive child")

            harness.send_signal(signal.SIGTERM)
            harness_code = harness.wait(timeout=5)
            self.assertEqual(
                harness_code, 128 + signal.SIGTERM, "SIGTERM did not exit via the cleanup path"
            )
            child_pid = int(pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(child_pid, 5),
                "interactive child was not terminated after SIGTERM to the runner",
            )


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
        self.assertIn(shlex.join(["any-write", "--plan", str(self.plan.resolve())]), stdout.getvalue())

    def test_orca_down_manual_command_is_shell_safe_for_paths_with_apostrophes(self) -> None:
        odd_home = Path(self.tmp.name) / "o'clock"
        odd_repo = odd_home / "repo"
        odd_repo.mkdir(parents=True)
        plan = approved_plan(odd_home, "LOAN-779", repo=odd_repo)
        down = subprocess.CompletedProcess([], 1, stdout="", stderr="no orca")
        stdout = StringIO()
        with (
            patch.dict(os.environ, {"AI_WORKFLOW_HOME": str(odd_home)}),
            patch("runner_common.run_orca", return_value=down),
            redirect_stdout(stdout),
        ):
            self.assertEqual(spawn_handoff("LOAN-779", write_command="any-write"), EXIT_ORCA_DOWN)
        printed = stdout.getvalue()
        self.assertIn(shlex.join(["any-write", "--plan", str(plan.resolve())]), printed)
        # The printed command must be valid shell syntax despite the apostrophe in the path.
        self.assertEqual(shlex.split(printed.splitlines()[-1])[-1], str(plan.resolve()))


class StatusTests(unittest.TestCase):
    def test_status_json_lists_only_this_adapters_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            approved_plan(home, "LOAN-779", repo=home)
            plan_dir = home / "plans" / "LOAN-779"
            (plan_dir / "x-write-1.log").touch()
            (plan_dir / "y-write-1.log").touch()
            stdout = StringIO()
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": tmp}), redirect_stdout(stdout):
                code = status(argparse.Namespace(ticket="LOAN-779", json=True), adapter=_adapter(home))
            payload = json.loads(stdout.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(payload["approved"])
        self.assertEqual(payload["branch"], "main")
        self.assertEqual([Path(p).name for p in payload["logs"]], ["x-write-1.log"])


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


class BuildParserTests(unittest.TestCase):
    def test_every_subcommand_is_wired_and_none_takes_a_runner(self) -> None:
        handlers = _handlers()
        root = build_parser("x", handlers)  # type: ignore[arg-type]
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
        root = build_parser("x", _handlers())  # type: ignore[arg-type]
        args = root.parse_args(["plan", "--ticket", "LOAN-1", "--prompt=-starts-with-dash"])
        self.assertEqual(positional_prompts(args), ["-starts-with-dash"])

    def test_explicit_and_positional_prompts_are_preserved(self) -> None:
        root = build_parser("x", _handlers())  # type: ignore[arg-type]
        args = root.parse_args(["review", "--prompt", "first", "second"])
        self.assertEqual(positional_prompts(args), ["first", "second"])

    def test_help_shows_the_shell_command_name_and_adapter_notes(self) -> None:
        root = build_parser("x", _handlers(), notes={"plan": "ADAPTER NOTE"})  # type: ignore[arg-type]
        stdout = StringIO()
        with redirect_stdout(stdout), self.assertRaises(SystemExit) as ctx:
            root.parse_args(["plan", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("usage: x-plan", stdout.getvalue())
        self.assertIn("ADAPTER NOTE", stdout.getvalue())
        stdout = StringIO()
        with redirect_stdout(stdout), self.assertRaises(SystemExit):
            root.parse_args(["status", "--help"])
        self.assertIn("usage: x-plan-status", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
