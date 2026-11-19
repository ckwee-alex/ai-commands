"""Start child processes, read their output, and clean up on exit."""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, TextIO

TRUTHY = {"1", "true", "yes"}
EventRenderer = Callable[[dict[str, Any], dict[str, bool], Optional[TextIO]], None]


def stream_mode(forced: str) -> bool:
    return forced.strip().lower() in TRUTHY or not sys.stdout.isatty()


def debug_argv(command: list[str], *, enabled: bool) -> None:
    """Print the command arguments on stderr with prompt text hidden."""
    if not enabled:
        return
    redacted_options = {"--append-system-prompt": "system-prompt", "--agents": "agents"}
    parts = command[:1]
    for option, value in zip(command, command[1:]):
        label = redacted_options.get(option)
        parts.append(f"<{label}:{len(value)}-chars>" if label else value)
    print("-> argv: " + " ".join(shlex.quote(part) for part in parts), file=sys.stderr)


def emit(text: str, log: TextIO | None, *, end: str = "\n") -> None:
    print(text, end=end, flush=True)
    if log:
        log.write(text + end)
        log.flush()


def emit_stderr(text: str, log: TextIO | None) -> None:
    print(text, file=sys.stderr, flush=True)
    if log:
        log.write(text + "\n")
        log.flush()


# --- child processes ----------------------------------------------------------


def _run_interactive_process(
    command: list[str], env: dict[str, str], *, stdin: TextIO | None
) -> int:
    # Deliberately no start_new_session: an interactive child must stay in the
    # terminal's foreground process group, or Ctrl-C/job-control signals no
    # longer reach it — confirmed via a pty that start_new_session breaks
    # SIGINT delivery to the child entirely. That means the cleanup below can
    # only target this specific pid, not a process group: a tool subprocess
    # the child itself spawns is not covered here, unlike the streamed
    # (non-interactive) path in run_streamed.
    with _route_termination_through_cleanup():
        process = subprocess.Popen(command, stdin=stdin, env=env)
        try:
            return process.wait()
        except BaseException:
            # SIGTERM/SIGHUP to this wrapper (routed through cleanup above) or
            # an interrupt must not leave the child running unattended.
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise


def run_interactive(command: list[str], env: dict[str, str], *, harness_label: str) -> int:
    # A TUI only attaches its keyboard handler to a read-write terminal descriptor.
    # Inheriting our own stdin gives it the same fd zsh gave us, which is what a bare
    # invocation gets. Reopening /dev/tty read-only produced a session that rendered
    # but ignored every keypress, so permission prompts could never be answered.
    # Only reopen when our stdin was replaced by a pipe.
    if sys.stdin.isatty():
        return _run_interactive_process(command, env, stdin=None)
    try:
        tty = open("/dev/tty", "r+")
    except OSError as error:
        raise SystemExit(
            f"Interactive {harness_label} needs a terminal, but stdin is not a TTY and "
            f"/dev/tty could not be opened: {error}"
        ) from error
    with tty:
        return _run_interactive_process(command, env, stdin=tty)


def _kill_process_group(process: subprocess.Popen[str], sig: int) -> None:
    # process.pid is the group leader (start_new_session=True), so this reaches
    # tool subprocesses the agent already spawned, not just the agent itself.
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


# Signals whose Python default action exits the process immediately without
# raising, so a bare `except BaseException` around the child never runs: the
# runner's own supervising terminal/job closing (SIGHUP) or being asked to stop
# (SIGTERM) would otherwise orphan an unsandboxed agent and its tools.
_TERMINATION_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


@contextmanager
def _route_termination_through_cleanup() -> Iterator[None]:
    def _raise(signum: int, frame: object) -> None:
        # A second termination signal could interrupt cleanup before the
        # SIGKILL fallback. Ignore both until the original handlers return.
        for sig in _TERMINATION_SIGNALS:
            signal.signal(sig, signal.SIG_IGN)
        raise SystemExit(128 + signum)

    previous = {sig: signal.signal(sig, _raise) for sig in _TERMINATION_SIGNALS}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


_POLL_INTERVAL = 0.05


def _drain_pipes_or_kill_group(
    process: subprocess.Popen[str], *threads: threading.Thread
) -> None:
    """Bound the wait for `threads` (readers of pipes `process` may share with
    descendants it spawned) and, if any is still blocked once the leader has
    already exited, escalate through the group so a completed run cannot hang
    on a tool subprocess that inherited a pipe and never closed it.
    """
    for thread in threads:
        thread.join(timeout=5)
    if any(thread.is_alive() for thread in threads):
        _kill_process_group(process, signal.SIGTERM)
        for thread in threads:
            thread.join(timeout=5)
        if any(thread.is_alive() for thread in threads):
            _kill_process_group(process, signal.SIGKILL)
            for thread in threads:
                thread.join()


def run_streamed(
    command: list[str],
    env: dict[str, str],
    *,
    harness_label: str,
    log_path: Path | None,
    render_event: EventRenderer,
) -> int:
    """Run a JSON-lines child, render each event, and mirror everything to a log.

    stdout and stderr are each drained on their own thread — a tool subprocess
    the agent spawns can inherit either pipe, so neither read() is guaranteed
    to see EOF on its own once the agent itself exits. The main thread polls
    for the agent's own exit (or a rendering error) instead of blocking on
    either pipe directly.
    """
    with _route_termination_through_cleanup(), ExitStack() as stack:
        log: TextIO | None = None
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log = stack.enter_context(log_path.open("a", encoding="utf-8"))
            log.write(f"\n--- {harness_label} run {datetime.now().isoformat()} ---\n")
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            # Its own session so a tool subprocess it spawns (a grandchild) can
            # be reached too: killing just this pid on exceptional exit leaves
            # any grandchild running, which an unsandboxed tool could use to
            # keep modifying the worktree.
            start_new_session=True,
        )
        stdout_pipe, stderr_pipe = process.stdout, process.stderr
        assert stdout_pipe is not None and stderr_pipe is not None
        stderr_chunks: list[str] = []
        stdout_errors: list[BaseException] = []
        state: dict[str, bool] = {}

        def drain_stdout() -> None:
            try:
                with stdout_pipe:
                    for line in stdout_pipe:
                        try:
                            render_event(json.loads(line), state, log)
                        except json.JSONDecodeError:
                            emit(line.rstrip(), log)
            except BaseException as error:  # noqa: BLE001 - re-raised on the main thread
                stdout_errors.append(error)

        def drain_stderr() -> None:
            with stderr_pipe:
                stderr_chunks.append(stderr_pipe.read())

        stderr_thread = threading.Thread(target=drain_stderr, name="stderr-drain", daemon=True)
        stdout_thread = threading.Thread(target=drain_stdout, name="stdout-drain", daemon=True)
        stderr_thread.start()
        stdout_thread.start()
        try:
            while True:
                if stdout_errors:
                    raise stdout_errors[0]
                try:
                    code = process.wait(timeout=_POLL_INTERVAL)
                    break
                except subprocess.TimeoutExpired:
                    continue
            _drain_pipes_or_kill_group(process, stdout_thread, stderr_thread)
            if stdout_errors:
                raise stdout_errors[0]
            stderr = "".join(stderr_chunks).strip()
            if stderr:
                emit_stderr(stderr, log)
        except BaseException:
            # A raise here (a full disk writing the log, SIGTERM/SIGHUP routed
            # through _route_termination_through_cleanup, an interrupt) must not
            # leave an unsandboxed plan/write child — or a tool subprocess it
            # already spawned — running unattended after we exit. Signal the
            # whole process group (start_new_session made this pid the group
            # leader), not just this one pid.
            _kill_process_group(process, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _kill_process_group(process, signal.SIGKILL)
                process.wait()
            else:
                # wait() only confirms the leader exited. A descendant that
                # ignored SIGTERM can still be alive; SIGKILL the group again to
                # catch it — a no-op once nothing in the group is left.
                _kill_process_group(process, signal.SIGKILL)
            stdout_thread.join(timeout=5)
            stderr_thread.join(timeout=5)
            raise
    return code
