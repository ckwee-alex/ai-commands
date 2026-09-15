#!/usr/bin/env python3
"""Harness-neutral runner plumbing shared by claude_runner.py and pi_runner.py.

Everything here is credential-free. It knows the plan store, argv parsing, prompt
collection, the JSON-lines stream loop, Orca handoff, and status reporting. It
never reads CLAUDE_*, LITELLM_*, or PI_* variables: each runner keeps its own
credentials, argv builder, child environment, and stream-event renderer, and
pins its own handoff target at the call site (`write_command="pi-write"` or
`write_command="claude-write"`). Nothing in this module can select the other
harness.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TextIO

try:
    from .plan_store import (
        is_valid_ticket,
        merge_implementation_log,
        plan_context_from_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        resolve_ticket,
    )
except ImportError:  # executed as a top-level module, not a package
    from plan_store import (  # type: ignore[no-redef]
        is_valid_ticket,
        merge_implementation_log,
        plan_context_from_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        resolve_ticket,
    )

EXIT_ORCA_DOWN = 3
WORKFLOW_USER_PROMPT = "Follow the workflow instructions and complete this task."
REVIEW_USER_PROMPT = "Review the current branch according to the workflow instructions."
TRUTHY = {"1", "true", "yes"}

CommandHandler = Callable[[argparse.Namespace], int]
EventRenderer = Callable[[dict[str, Any], dict[str, bool], TextIO | None], None]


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
    if not sys.stdin.isatty():
        stdin = sys.stdin.read()
        if stdin.strip():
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
    paths: dict[str, str]

    @property
    def approved(self) -> Path:
        return Path(self.paths["approvedPath"])

    @property
    def plan_dir(self) -> str:
        return self.paths["planDir"]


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


def plan_prompt_values(request: PlanRequest, *, handoff_command: str) -> dict[str, str]:
    return {
        **request.paths,
        "reportStyleCss": str(report_style_css()),
        "userRequest": "\n\n".join(request.prompts) or f"Research and plan {request.ticket}.",
        "handoffCommand": handoff_command,
    }


def plan_user_prompt(ticket: str) -> str:
    return f"Plan {ticket} according to the workflow instructions."


def after_plan(
    code: int,
    approved: Path,
    *,
    no_handoff: bool,
    handoff: Callable[[], int],
) -> int:
    if code == 0 and approved.is_file() and not no_handoff:
        return handoff()
    if code == 0 and not approved.is_file():
        print(f"-> Awaiting approval marker: {approved}")
    return code


def write_prompt_values(
    plan_arg: str | None,
    prompts: list[str],
    *,
    patch_log_command: Callable[[str], str],
) -> tuple[dict[str, str], str | None]:
    """Template values for the write phase plus the ticket the plan path implies."""
    values = {
        "planPath": "",
        "planDir": "",
        "implementationLogPath": "",
        "metaPath": "",
        "userRequest": "\n\n".join(prompts) or "Implement the requested change.",
        "patchLogCommand": patch_log_command(""),
    }
    if not plan_arg:
        return values, None
    plan = existing_plan(plan_arg)
    context = plan_context_from_path(plan)
    ticket = context.pop("ticketId") or None
    values |= {
        **context,
        "userRequest": "\n\n".join(prompts) or f"Implement the approved plan at {plan}.",
        "patchLogCommand": patch_log_command(str(plan)),
    }
    return values, ticket


def write_user_prompt(ticket: str | None) -> str:
    if ticket:
        return f"Implement {ticket} according to the workflow instructions."
    return "Implement the request according to the workflow instructions."


def review_plan_path(args: argparse.Namespace) -> str:
    plan_arg = getattr(args, "plan", None)
    return str(existing_plan(plan_arg)) if plan_arg else ""


def review_prompt_values(
    prompts: list[str],
    plan_path: str,
    *,
    review_evidence: str,
) -> dict[str, str]:
    return {
        "userRequest": "\n\n".join(prompts) or "Review the current branch changes.",
        "planPath": plan_path,
        "reviewEvidence": review_evidence,
    }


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


def run_interactive(command: list[str], env: dict[str, str], *, harness: str) -> int:
    # A TUI only attaches its keyboard handler to a read-write terminal descriptor.
    # Inheriting our own stdin gives it the same fd zsh gave us, which is what a bare
    # invocation gets. Reopening /dev/tty read-only produced a session that rendered
    # but ignored every keypress, so permission prompts could never be answered.
    # Only reopen when our stdin was replaced by a pipe.
    if sys.stdin.isatty():
        return subprocess.run(command, env=env, check=False).returncode
    try:
        tty = open("/dev/tty", "r+")
    except OSError as error:
        raise SystemExit(
            f"Interactive {harness} needs a terminal, but stdin is not a TTY and "
            f"/dev/tty could not be opened: {error}"
        ) from error
    with tty:
        return subprocess.run(command, stdin=tty, env=env, check=False).returncode


def run_streamed(
    command: list[str],
    env: dict[str, str],
    *,
    harness: str,
    log_path: Path | None,
    render_event: EventRenderer,
) -> int:
    """Run a JSON-lines child, render each event, and mirror everything to a log.

    stderr is drained on a thread so a chatty child cannot deadlock against the
    stdout pipe we are reading.
    """
    log: TextIO | None = None
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log = log_path.open("a", encoding="utf-8")
        log.write(f"\n--- {harness} run {datetime.now().isoformat()} ---\n")
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    stderr_chunks: list[str] = []
    stderr_thread = threading.Thread(
        target=lambda: stderr_chunks.append(process.stderr.read()),
        name=f"{harness}-stderr-drain",
        daemon=True,
    )
    stderr_thread.start()
    state: dict[str, bool] = {}
    try:
        for line in process.stdout:
            try:
                render_event(json.loads(line), state, log)
            except json.JSONDecodeError:
                emit(line.rstrip(), log)
        code = process.wait()
        stderr_thread.join()
        stderr = "".join(stderr_chunks).strip()
        if stderr:
            emit_stderr(stderr, log)
    finally:
        if log:
            log.close()
    return code


# --- Orca handoff -------------------------------------------------------------


def run_orca(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    binary = os.environ.get("ORCA_BIN", "orca")
    try:
        return subprocess.run(
            [binary, *arguments],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise SystemExit(f"Could not run {binary}: {error}") from error


def spawn_handoff(ticket: str, *, write_command: str) -> int:
    """Start `write_command --plan <plan>` in an Orca terminal at the plan's repo.

    The caller pins `write_command` to its own harness. There is no argument,
    environment variable, or flag that lets one adapter start the other's writer.
    """
    paths = plan_paths(ticket)
    plan = Path(paths["planPath"])
    approved = Path(paths["approvedPath"])
    if not plan.is_file():
        raise SystemExit(f"Plan not found: {plan}")
    if not approved.is_file():
        raise SystemExit(f"Plan is not approved; missing {approved}")
    meta = read_meta(paths)
    if meta.get("ticketId") != ticket:
        raise SystemExit(
            f"Plan metadata ticket mismatch: expected {ticket}, found {meta.get('ticketId')!r}"
        )
    repo_root_value = meta.get("repoRoot")
    if not isinstance(repo_root_value, str) or not repo_root_value.strip():
        raise SystemExit(f"Plan metadata has no repoRoot: {paths['metaPath']}")
    repo_root = Path(repo_root_value).expanduser().resolve()
    if not repo_root.is_dir():
        raise SystemExit(f"Plan repository no longer exists: {repo_root}")
    if run_orca(["status", "--json"]).returncode != 0:
        print("-> Orca is unavailable; run manually:")
        print(f"   {write_command} --plan '{plan}'")
        return EXIT_ORCA_DOWN
    command = shlex.join([write_command, "--plan", str(plan)])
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


def run_status(args: argparse.Namespace, *, log_glob: str) -> int:
    ticket = validate_ticket(args.ticket)
    paths = plan_paths(ticket)
    metadata: dict[str, Any] = {}
    if Path(paths["metaPath"]).is_file():
        metadata = read_meta(paths)
    payload = {
        **paths,
        "repoRoot": metadata.get("repoRoot", paths["repoRoot"]),
        "branch": metadata.get("branch"),
        "hasPlan": Path(paths["planPath"]).is_file(),
        "hasHtml": Path(paths["planHtmlPath"]).is_file(),
        "approved": Path(paths["approvedPath"]).is_file(),
        "hasImplementationLog": Path(paths["implementationLogPath"]).is_file(),
        "logs": [str(path) for path in sorted(Path(paths["planDir"]).glob(log_glob))],
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Ticket: {ticket}")
        print(f"Plan: {paths['planPath']} ({'present' if payload['hasPlan'] else 'missing'})")
        print(f"HTML: {paths['planHtmlPath']} ({'present' if payload['hasHtml'] else 'missing'})")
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


def _add_prompt_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--prompt-file")
    command.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        help="Prompt text; use --prompt=-text when it begins with a dash",
    )
    command.add_argument("prompts", nargs="*")


def build_parser(prog: str, handlers: dict[str, CommandHandler]) -> argparse.ArgumentParser:
    """The six subcommands both adapters expose, wired to that adapter's handlers.

    `handlers` maps plan/write/review/handoff/status/patch-log to callables. No
    subcommand accepts a runner or harness selector.
    """
    root = argparse.ArgumentParser(prog=prog)
    commands = root.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan")
    plan.add_argument("--ticket")
    _add_prompt_arguments(plan)
    plan.add_argument("--no-handoff", action="store_true")
    plan.add_argument("--replan", action="store_true")
    plan.set_defaults(run=handlers["plan"])

    write = commands.add_parser("write")
    write.add_argument("--plan")
    _add_prompt_arguments(write)
    write.set_defaults(run=handlers["write"])

    review = commands.add_parser("review")
    review.add_argument("--plan")
    _add_prompt_arguments(review)
    review.set_defaults(run=handlers["review"])

    handoff = commands.add_parser("handoff")
    handoff.add_argument("ticket", nargs="?")
    handoff.set_defaults(run=handlers["handoff"])

    status = commands.add_parser("status")
    status.add_argument("ticket")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=handlers["status"])

    patch = commands.add_parser("patch-log")
    patch.add_argument("--plan", required=True)
    patch.add_argument("--json", required=True)
    patch.set_defaults(run=handlers["patch-log"])
    return root
