#!/usr/bin/env python3.15
"""Tests for child process input, output, and cleanup."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from process_io import debug_argv, run_streamed, stream_mode


class RunnerValueHelperTests(unittest.TestCase):
    def test_stream_mode_is_forced_by_truthy_value_or_non_tty(self) -> None:
        with patch("process_io.sys.stdout") as stdout:
            stdout.isatty.return_value = True
            self.assertTrue(stream_mode("1"))
            self.assertTrue(stream_mode(" TRUE "))
            self.assertFalse(stream_mode(""))
            self.assertFalse(stream_mode("0"))
            stdout.isatty.return_value = False
            self.assertTrue(stream_mode(""))

    def test_debug_argv_hides_parent_and_subagent_prompts(self) -> None:
        command = ["claude", "--agents", "AGENT RULES", "--append-system-prompt", "SECRET PROMPT", "user text"]
        stderr = StringIO()
        with redirect_stderr(stderr):
            debug_argv(command, enabled=False)
        self.assertEqual(stderr.getvalue(), "")
        with redirect_stderr(stderr):
            debug_argv(command, enabled=True)
        self.assertIn("<system-prompt:13-chars>", stderr.getvalue())
        self.assertNotIn("SECRET PROMPT", stderr.getvalue())
        self.assertNotIn("AGENT RULES", stderr.getvalue())
        self.assertIn("'user text'", stderr.getvalue())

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
                "from process_io import run_streamed\n"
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

    def test_a_second_termination_signal_does_not_interrupt_cleanup(
        self,
    ) -> None:
        # A second signal must not interrupt process.wait() while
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
                "from process_io import run_streamed\n"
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
            harness.send_signal(signal.SIGHUP)
            harness_code = harness.wait(timeout=10)
            self.assertEqual(harness_code, 128 + signal.SIGTERM)

            child_pid = int(pid_file.read_text(encoding="utf-8"))
            self.assertTrue(
                self._assert_dead_within(child_pid, 10),
                "agent survived: SIGHUP interrupted the SIGKILL fallback",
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
                "import process_io\n"
                f"open({str(ready_file)!r}, 'w').write('1')\n"
                "process_io._run_interactive_process(\n"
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


if __name__ == "__main__":
    unittest.main()
