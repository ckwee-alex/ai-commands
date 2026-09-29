#!/usr/bin/env python3
"""Harness-neutral runner plumbing shared by claude_runner.py and pi_runner.py.

Everything here is credential-free. It knows the plan store, argv parsing, prompt
collection, the three phase flows (plan, write, review), the JSON-lines stream
loop, Orca handoff, and status reporting. It never reads CLAUDE_*, LITELLM_*, or
PI_* variables: where a behaviour depends on one (debug output, stream mode, the
adapter's home directory) the runner reads the variable and passes the value in.
Each runner keeps its own credentials, argv builder, child environment, and
stream-event renderer, and pins its own handoff target at the call site
(`write_command="pi-write"` or `write_command="claude-write"`). Nothing in this
module can select the other harness.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, TextIO

try:
    from .plan_store import (
        PlanPaths,
        is_valid_ticket,
        merge_implementation_log,
        plan_context_from_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        resolve_ticket,
        write_meta,
    )
    from .prompt_render import load_system_prompt, render_context
except ImportError:  # executed as a top-level module, not a package
    from plan_store import (  # type: ignore[no-redef]
        PlanPaths,
        is_valid_ticket,
        merge_implementation_log,
        plan_context_from_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        resolve_ticket,
        write_meta,
    )
    from prompt_render import load_system_prompt, render_context  # type: ignore[no-redef]

EXIT_ORCA_DOWN = 3
WORKFLOW_USER_PROMPT = "Follow the workflow instructions and complete this task."
REVIEW_USER_PROMPT = "Review the current branch according to the workflow instructions."
TRUTHY = {"1", "true", "yes"}

CommandHandler = Callable[[argparse.Namespace], int]
EventRenderer = Callable[[dict[str, Any], dict[str, bool], TextIO | None], None]


# --- the adapter's identity ----------------------------------------------------


@dataclass(frozen=True)
class Adapter:
    """What the shared phase flows need to know about the harness calling them.

    `name` is both the command prefix (`pi-handoff`, `claude-write`) and the log
    file prefix (`pi-plan-*.log`). The runner builds this from its own environment
    reads; nothing here is read from the environment.
    """

    name: str
    label: str
    log_root: Path
    patch_log_command: Callable[[str], str]
    review_evidence: str


@dataclass(frozen=True)
class PhaseInvocation:
    """One rendered phase, ready for the runner to turn into a child process."""

    phase: str
    system_prompt: str
    user_prompt: str
    log_path: Path
    plan_dir: Path | None


PhaseRunner = Callable[[PhaseInvocation], int]


# --- adapter-neutral helpers over runner-supplied values -------------------------


def resolve_commands_home(configured: str, adapter_dir: str) -> Path:
    return Path(configured.strip() or Path.home() / "Documents" / "ai-commands" / adapter_dir)


def stream_mode(forced: str) -> bool:
    return forced.strip().lower() in TRUTHY or not sys.stdout.isatty()


def debug_argv(command: list[str], *, enabled: bool) -> None:
    """Print argv on stderr with the system prompt replaced by its length."""
    if not enabled:
        return
    parts = [
        f"<system-prompt:{len(arg)}-chars>"
        if index and command[index - 1] == "--append-system-prompt"
        else arg
        for index, arg in enumerate(command)
    ]
    print("-> argv: " + " ".join(shlex.quote(part) for part in parts), file=sys.stderr)


def patch_log_shell_command(runner_script: Path, plan_path: str) -> str:
    return shlex.join(
        ["python3", str(runner_script), "patch-log", "--plan", plan_path, "--json", '{"step":"status"}']
    )


def command_log_path(adapter: Adapter, kind: str, directory: Path | None) -> Path:
    root = directory if directory else adapter.log_root
    return root / f"{adapter.name}-{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.log"


# --- tickets, prompts, stdin -------------------------------------------------


def validate_ticket(ticket: str | None) -> str:
    if not ticket:
        raise SystemExit("A ticket ID is required (for example, LOAN-12345).")
    if not is_valid_ticket(ticket):
        raise SystemExit(f"Invalid ticket ID: {ticket!r}")
    return ticket


def read_stdin() -> str | None:
    if sys.stdin.isatty():
        return None
    text = sys.stdin.read()
    return text if text.strip() else None


def positional_prompts(args: argparse.Namespace) -> list[str]:
    explicit = list(getattr(args, "prompt_options", []) or [])
    positional = list(getattr(args, "prompts", []) or [])
    return [*explicit, *positional]


def read_user_prompts(args: argparse.Namespace) -> list[str]:
    prompts = positional_prompts(args)
    prompt_file = getattr(args, "prompt_file", None)
    if prompt_file:
        path = Path(prompt_file).expanduser()
        if not path.is_file():
            raise SystemExit(f"Prompt file not found: {path}")
        prompts.append(path.read_text(encoding="utf-8"))
    stdin = read_stdin()
    if stdin is not None:
        prompts.append(stdin)
    return prompts


def existing_plan(plan_path: str) -> Path:
    plan = Path(plan_path).expanduser().resolve()
    if not plan.is_file():
        raise SystemExit(f"Plan not found: {plan}")
    return plan


# --- phase inputs ---------------------------------------------------------------


@dataclass(frozen=True)
class PlanRequest:
    ticket: str
    prompts: list[str]
    paths: PlanPaths


def resolve_plan_request(args: argparse.Namespace) -> PlanRequest:
    try:
        inputs = resolve_plan_inputs(
            explicit_ticket=args.ticket,
            positional=positional_prompts(args),
            prompt_file=args.prompt_file,
            stdin_text=read_stdin(),
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    ticket = validate_ticket(inputs.ticket)
    if inputs.ticket_inferred:
        print(f"-> Resolved ticket ID: {ticket}")
    return PlanRequest(ticket=ticket, prompts=inputs.prompts, paths=plan_paths(ticket))


def plan_context_pairs(request: PlanRequest, *, handoff_command: str) -> list[tuple[str, str]]:
    values = request.paths.as_template_values()
    user_request = "\n\n".join(request.prompts) or f"Research and plan {request.ticket}."
    return [
        ("Ticket", request.ticket),
        ("User request", user_request),
        ("Plan path", values["planPath"]),
        ("Plan HTML path", values["planHtmlPath"]),
        ("Report stylesheet", str(report_style_css())),
        ("Repository root", values["repoRoot"]),
        ("Approval marker", values["approvedPath"]),
        ("Handoff command", handoff_command),
    ]


def plan_user_prompt(ticket: str) -> str:
    return f"Plan {ticket} according to the workflow instructions."


def handoff_when_approved(
    code: int,
    approved: Path,
    *,
    no_handoff: bool,
    handoff: Callable[[], int],
) -> int:
    """After a planning run: hand off if the plan was approved, else say what is awaited."""
    if code == 0 and approved.is_file() and not no_handoff:
        return handoff()
    if code == 0 and not approved.is_file():
        print(f"-> Awaiting approval marker: {approved}")
    return code


@dataclass(frozen=True)
class WriteContext:
    """Context facts for the write phase plus what the plan path implied."""

    values: dict[str, str]
    ticket: str | None
    plan_dir: Path | None


def write_context(
    plan_arg: str | None,
    prompts: list[str],
    *,
    patch_log_command: Callable[[str], str],
) -> WriteContext:
    values = {
        "planPath": "",
        "planDir": "",
        "implementationLogPath": "",
        "metaPath": "",
        "userRequest": "\n\n".join(prompts) or "Implement the requested change.",
        "patchLogCommand": patch_log_command(""),
    }
    if not plan_arg:
        return WriteContext(values=values, ticket=None, plan_dir=None)
    plan = existing_plan(plan_arg)
    context = plan_context_from_path(plan)
    ticket = context.pop("ticketId") or None
    values |= {
        **context,
        "userRequest": "\n\n".join(prompts) or f"Implement the approved plan at {plan}.",
        "patchLogCommand": patch_log_command(str(plan)),
    }
    return WriteContext(values=values, ticket=ticket, plan_dir=plan.parent)


def write_context_pairs(context: WriteContext) -> list[tuple[str, str]]:
    values = context.values
    return [
        ("Plan path", values["planPath"]),
        ("Plan directory", values["planDir"]),
        ("Implementation log", values["implementationLogPath"]),
        ("Lifecycle metadata", values["metaPath"]),
        ("Patch-log command", values["patchLogCommand"]),
        ("User request", values["userRequest"]),
    ]


def write_user_prompt(ticket: str | None) -> str:
    if ticket:
        return f"Implement {ticket} according to the workflow instructions."
    return "Implement the request according to the workflow instructions."


def review_plan_path(args: argparse.Namespace) -> str:
    plan_arg = getattr(args, "plan", None)
    return str(existing_plan(plan_arg)) if plan_arg else ""


def review_context_pairs(
    prompts: list[str],
    plan_path: str,
    *,
    review_evidence: str,
) -> list[tuple[str, str]]:
    user_request = "\n\n".join(prompts) or "Review the current branch changes."
    return [
        ("User request", user_request),
        ("Plan path", plan_path),
        ("Available evidence tools", review_evidence),
    ]


# --- phase flows ------------------------------------------------------------------


def plan_phase(
    args: argparse.Namespace,
    adapter: Adapter,
    *,
    run_phase: PhaseRunner,
    handoff: Callable[[str], int],
) -> int:
    """Plan: resolve the ticket, render the plan prompt, run it, hand off when approved.

    `handoff` is the runner's pinned writer launcher (`run_handoff_for`); this
    function never chooses a writer.
    """
    request = resolve_plan_request(args)
    ticket, paths = request.ticket, request.paths
    if paths.approved.exists() and not args.replan:
        print(f"-> Approved plan already exists: {paths.plan}")
        return handoff(ticket) if not args.no_handoff else 0
    if args.replan:
        paths.approved.unlink(missing_ok=True)
    write_meta(ticket)
    pairs = plan_context_pairs(request, handoff_command=f"{adapter.name}-handoff {ticket}")
    user_prompt = "\n\n".join(part for part in (plan_user_prompt(ticket), render_context(pairs)) if part)
    code = run_phase(
        PhaseInvocation(
            phase="plan",
            system_prompt=load_system_prompt("plan"),
            user_prompt=user_prompt,
            log_path=command_log_path(adapter, "plan", paths.plan_dir),
            plan_dir=paths.plan_dir,
        )
    )
    return handoff_when_approved(
        code, paths.approved, no_handoff=args.no_handoff, handoff=lambda: handoff(ticket)
    )


def write_phase(args: argparse.Namespace, adapter: Adapter, *, run_phase: PhaseRunner) -> int:
    prompts = read_user_prompts(args)
    context = write_context(
        getattr(args, "plan", None), prompts, patch_log_command=adapter.patch_log_command
    )
    user_prompt = "\n\n".join(
        part
        for part in (write_user_prompt(context.ticket), render_context(write_context_pairs(context)))
        if part
    )
    return run_phase(
        PhaseInvocation(
            phase="write",
            system_prompt=load_system_prompt("write"),
            user_prompt=user_prompt,
            log_path=command_log_path(adapter, "write", context.plan_dir),
            plan_dir=context.plan_dir,
        )
    )


def review_phase(args: argparse.Namespace, adapter: Adapter, *, run_phase: PhaseRunner) -> int:
    prompts = read_user_prompts(args)
    plan_path = review_plan_path(args)
    plan_dir = Path(plan_path).parent if plan_path else None
    pairs = review_context_pairs(prompts, plan_path, review_evidence=adapter.review_evidence)
    user_prompt = "\n\n".join(part for part in (REVIEW_USER_PROMPT, render_context(pairs)) if part)
    return run_phase(
        PhaseInvocation(
            phase="review",
            system_prompt=load_system_prompt("review"),
            user_prompt=user_prompt,
            log_path=command_log_path(adapter, "review", plan_dir),
            plan_dir=plan_dir,
        )
    )


# --- output -------------------------------------------------------------------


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
        # One-shot: an impatient second SIGTERM/SIGHUP while the first
        # delivery's cleanup is already running (blocked in process.wait, for
        # example) would otherwise raise another SystemExit right there,
        # abandoning that cleanup before its SIGKILL fallback ever runs.
        # Ignore further signals of this kind until the real handler is
        # restored below, once cleanup is fully done either way.
        signal.signal(signum, signal.SIG_IGN)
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
    log: TextIO | None = None
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log = log_path.open("a", encoding="utf-8")
        log.write(f"\n--- {harness_label} run {datetime.now().isoformat()} ---\n")
    with _route_termination_through_cleanup():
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
        assert process.stdout is not None
        assert process.stderr is not None
        stderr_chunks: list[str] = []
        stdout_errors: list[BaseException] = []
        state: dict[str, bool] = {}

        def drain_stdout() -> None:
            try:
                for line in process.stdout:  # type: ignore[union-attr]
                    try:
                        render_event(json.loads(line), state, log)
                    except json.JSONDecodeError:
                        emit(line.rstrip(), log)
            except BaseException as error:  # noqa: BLE001 - re-raised on the main thread
                stdout_errors.append(error)

        stderr_thread = threading.Thread(
            target=lambda: stderr_chunks.append(process.stderr.read()),  # type: ignore[union-attr]
            name="stderr-drain",
            daemon=True,
        )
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
        finally:
            if log:
                log.close()
    return code


# --- Orca handoff -------------------------------------------------------------

# Orca is a generic terminal launcher, not a harness — it needs neither adapter's
# credentials. subprocess.run inherits the caller's full environment by default,
# so strip these prefixes explicitly to keep this module's "credential-free"
# contract even though the calling runner's own process still holds its key.
_ORCA_STRIPPED_PREFIXES = ("LITELLM_", "PI_", "CLAUDE_", "ANTHROPIC_")


def run_orca(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    binary = os.environ.get("ORCA_BIN", "orca")
    env = {k: v for k, v in os.environ.items() if not k.startswith(_ORCA_STRIPPED_PREFIXES)}
    try:
        return subprocess.run(
            [binary, *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    except OSError as error:
        return subprocess.CompletedProcess(
            [binary, *arguments], returncode=1, stdout="", stderr=f"Could not run {binary}: {error}"
        )


def spawn_handoff(ticket: str, *, write_command: str) -> int:
    """Start `write_command --plan <plan>` in an Orca terminal at the plan's repo.

    The caller pins `write_command` to its own harness. There is no argument,
    environment variable, or flag that lets one adapter start the other's writer.
    """
    paths = plan_paths(ticket)
    if not paths.plan.is_file():
        raise SystemExit(f"Plan not found: {paths.plan}")
    if not paths.approved.is_file():
        raise SystemExit(f"Plan is not approved; missing {paths.approved}")
    meta = read_meta(paths.meta)
    if meta.get("ticketId") != ticket:
        raise SystemExit(
            f"Plan metadata ticket mismatch: expected {ticket}, found {meta.get('ticketId')!r}"
        )
    repo_root_value = meta.get("repoRoot")
    if not isinstance(repo_root_value, str) or not repo_root_value.strip():
        raise SystemExit(f"Plan metadata has no repoRoot: {paths.meta}")
    repo_root = Path(repo_root_value).expanduser().resolve()
    if not repo_root.is_dir():
        raise SystemExit(f"Plan repository no longer exists: {repo_root}")
    command = shlex.join([write_command, "--plan", str(paths.plan)])
    if run_orca(["status", "--json"]).returncode != 0:
        print("-> Orca is unavailable; run manually:")
        print(f"   {command}")
        return EXIT_ORCA_DOWN
    created = run_orca(
        [
            "terminal",
            "create",
            "--worktree",
            f"path:{repo_root}",
            "--title",
            f"{write_command}: {ticket}",
            "--command",
            command,
            "--json",
        ]
    )
    if created.returncode:
        raise SystemExit(created.stderr.strip() or created.stdout.strip())
    print(f"-> Handoff started in {repo_root}")
    return 0


def handoff_ticket(args: argparse.Namespace) -> str:
    return validate_ticket(resolve_ticket(args.ticket, []))


# --- status and implementation log ------------------------------------------


def status(args: argparse.Namespace, *, adapter: Adapter) -> int:
    ticket = validate_ticket(args.ticket)
    paths = plan_paths(ticket)
    metadata: dict[str, Any] = read_meta(paths.meta) if paths.meta.is_file() else {}
    payload = {
        **paths.as_template_values(),
        "repoRoot": metadata.get("repoRoot", str(paths.repo_root)),
        "branch": metadata.get("branch"),
        "hasPlan": paths.plan.is_file(),
        "hasHtml": paths.plan_html.is_file(),
        "approved": paths.approved.is_file(),
        "hasImplementationLog": paths.implementation_log.is_file(),
        "logs": [str(path) for path in sorted(paths.plan_dir.glob(f"{adapter.name}-*.log"))],
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Ticket: {ticket}")
        print(f"Plan: {paths.plan} ({'present' if payload['hasPlan'] else 'missing'})")
        print(f"HTML: {paths.plan_html} ({'present' if payload['hasHtml'] else 'missing'})")
        print(f"Approval: {'approved' if payload['approved'] else 'pending'}")
        print(f"Implementation log: {'present' if payload['hasImplementationLog'] else 'missing'}")
        print(f"Stream logs: {len(payload['logs'])}")
    return 0


def patch_log(args: argparse.Namespace) -> int:
    plan = existing_plan(args.plan)
    try:
        updates = json.loads(args.json)
    except json.JSONDecodeError as error:
        raise SystemExit(f"Invalid JSON: {error}") from error
    if not isinstance(updates, dict):
        raise SystemExit("--json must contain an object")
    path = plan.parent / "implementation-log.json"
    merge_implementation_log(path, updates)
    print(path)
    return 0


# --- argv -----------------------------------------------------------------------

# Shell-facing names for each subcommand; `{prefix}` is the adapter name.
COMMAND_NAMES = {
    "plan": "{prefix}-plan",
    "write": "{prefix}-write",
    "review": "{prefix}-review",
    "handoff": "{prefix}-handoff",
    "status": "{prefix}-plan-status",
    "patch-log": "{prefix}-patch-log",
}


def _add_prompt_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--prompt-file", metavar="PATH", help="read prompt text from a file")
    command.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        metavar="TEXT",
        help="prompt text; repeatable. Use --prompt=-text when it begins with a dash",
    )
    command.add_argument("prompts", nargs="*", help="prompt text")


def build_parser(
    prefix: str,
    handlers: dict[str, CommandHandler],
    *,
    notes: dict[str, str] | None = None,
) -> argparse.ArgumentParser:
    """The six subcommands both adapters expose, wired to that adapter's handlers.

    `prefix` names the adapter (`pi`, `claude`) so `--help` shows the shell command
    the user typed. `notes` adds an adapter-specific epilog per subcommand; this is
    the only place harness-specific help text lives, so the shell wrappers carry
    none. No subcommand accepts a runner or harness selector.
    """
    notes = notes or {}
    root = argparse.ArgumentParser(prog=f"{prefix}-commands")
    commands = root.add_subparsers(dest="command", required=True)

    def subparser(name: str, description: str) -> argparse.ArgumentParser:
        return commands.add_parser(
            name,
            prog=COMMAND_NAMES[name].format(prefix=prefix),
            description=description,
            epilog=notes.get(name),
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    plan = subparser("plan", "Research and write plan.md + plan.html for a ticket, then hand off once approved.")
    plan.add_argument(
        "--ticket",
        metavar="TICKET",
        help="Jira ticket id (e.g. LOAN-12345); inferred from a Jira URL, the prompt, or the branch when omitted",
    )
    _add_prompt_arguments(plan)
    plan.add_argument("--no-handoff", action="store_true", help="plan only; never start the writer")
    plan.add_argument("--replan", action="store_true", help="clear the approval marker and plan again")
    plan.set_defaults(run=handlers["plan"])

    write = subparser("write", "Implement a request or an approved plan.")
    write.add_argument("--plan", metavar="PATH", help="approved plan.md to implement")
    _add_prompt_arguments(write)
    write.set_defaults(run=handlers["write"])

    review = subparser("review", "Read-only review of the current branch, optionally against a plan.")
    review.add_argument("--plan", metavar="PATH", help="approved plan.md to review against")
    _add_prompt_arguments(review)
    review.set_defaults(run=handlers["review"])

    handoff = subparser("handoff", f"Start {prefix}-write for an approved plan in an Orca terminal.")
    handoff.add_argument("ticket", nargs="?", help="ticket id; inferred from the branch when omitted")
    handoff.set_defaults(run=handlers["handoff"])

    status = subparser("status", "Show plan artifacts and stream-mode logs for a ticket.")
    status.add_argument("ticket")
    status.add_argument("--json", action="store_true", help="machine-readable output")
    status.set_defaults(run=handlers["status"])

    patch = subparser("patch-log", "Merge keys into plans/<TICKET>/implementation-log.json.")
    patch.add_argument("--plan", required=True, metavar="PATH")
    patch.add_argument("--json", required=True, metavar="OBJECT")
    patch.set_defaults(run=handlers["patch-log"])
    return root
