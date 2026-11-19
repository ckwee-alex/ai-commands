"""Run plan and write phases and manage Orca handoff."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

try:
    from .plan_store import (
        PlanPaths,
        implementation_log_path,
        is_valid_ticket,
        merge_implementation_log,
        meta_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        ticket_from_plan_path,
        write_meta,
    )
    from .prompt_render import load_system_prompt, render_context
except ImportError:  # executed as a top-level module, not a package
    from plan_store import (  # type: ignore[no-redef]
        PlanPaths,
        implementation_log_path,
        is_valid_ticket,
        merge_implementation_log,
        meta_path,
        plan_paths,
        read_meta,
        report_style_css,
        resolve_plan_inputs,
        ticket_from_plan_path,
        write_meta,
    )
    from prompt_render import load_system_prompt, render_context  # type: ignore[no-redef]

EXIT_ORCA_DOWN = 3


@dataclass(frozen=True)
class PhaseInvocation:
    """One rendered phase, ready for the runner to turn into a child process."""

    phase: str
    system_prompt: str
    user_prompt: str
    log_path: Path
    plan_dir: Path | None
    planning_ticket: str | None = None


PhaseRunner = Callable[[PhaseInvocation], int]


def patch_log_shell_command(runner_script: Path, plan: Path) -> str:
    return shlex.join(
        [sys.executable, str(runner_script), "patch-log", "--plan", str(plan), "--json", '{"step":"status"}']
    )


def command_log_path(kind: str, directory: Path) -> Path:
    return directory / f"claude-{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.log"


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
    return PlanRequest(prompts=inputs.prompts, paths=plan_paths(ticket))


def plan_context_pairs(request: PlanRequest, *, automatic_launch: bool) -> list[tuple[str, str]]:
    paths = request.paths
    user_request = "\n\n".join(request.prompts) or f"Research and plan {paths.ticket}."
    return [
        ("Ticket", paths.ticket),
        ("User request", user_request),
        ("Plan path", str(paths.plan)),
        ("Plan HTML path", str(paths.plan_html)),
        ("Report stylesheet", str(report_style_css())),
        ("Repository root", str(paths.repo_root)),
        ("Approval marker", str(paths.approved)),
        ("Implementation launch", "Automatic" if automatic_launch else "Manual"),
        (
            "Fallback implementation command" if automatic_launch else "Manual implementation command",
            f"claude-delegate {paths.ticket}",
        ),
    ]


# --- phase flows ------------------------------------------------------------------


def plan_phase(args: argparse.Namespace, *, runner_script: Path, run_phase: PhaseRunner) -> int:
    request = resolve_plan_request(args)
    paths = request.paths
    ticket = paths.ticket
    if paths.approved.is_file() and not args.replan:
        if not paths.plan.is_file():
            raise SystemExit(f"Plan not found: {paths.plan}")
        print(f"-> Approved plan already exists: {paths.plan}")
        return 0 if args.no_handoff else spawn_handoff(ticket, runner_script=runner_script)
    if args.replan:
        paths.approved.unlink(missing_ok=True)
    write_meta(ticket)
    context = render_context(plan_context_pairs(request, automatic_launch=not args.no_handoff))
    code = run_phase(
        PhaseInvocation(
            phase="plan",
            system_prompt=load_system_prompt("plan"),
            user_prompt=f"Plan {ticket} according to the workflow instructions.\n\n{context}",
            log_path=command_log_path("plan", paths.plan_dir),
            plan_dir=paths.plan_dir,
            planning_ticket=ticket,
        )
    )
    if code == 0:
        if not paths.approved.is_file():
            print(f"-> Awaiting approval marker: {paths.approved}")
        elif not args.no_handoff:
            return spawn_handoff(ticket, runner_script=runner_script)
    return code


def write_phase(
    args: argparse.Namespace,
    *,
    commands_home: Path,
    run_phase: PhaseRunner,
    expected_ticket: str | None = None,
) -> int:
    plan = existing_plan(args.plan) if args.plan else None
    plan_dir = None
    subject = "the request"
    default_request = "Implement the requested change."
    pairs: list[tuple[str, str]] = []
    if plan:
        subject, repo_root = approved_plan_location(
            plan, ticket=expected_ticket or ticket_from_plan_path(plan)
        )
        if Path.cwd().resolve() != repo_root:
            raise SystemExit(f"Run this command from the plan repository: {repo_root}")
        plan_dir = plan.parent
        pairs = [
            ("Plan path", str(plan)),
            ("Plan directory", str(plan_dir)),
            ("Implementation log", str(implementation_log_path(plan_dir))),
            ("Lifecycle metadata", str(meta_path(plan_dir))),
            ("Patch-log command", patch_log_shell_command(commands_home / "claude_runner.py", plan)),
        ]
        default_request = f"Implement the approved plan at {plan}."
    user_request = "\n\n".join(read_user_prompts(args)) or default_request
    pairs.append(("User request", user_request))
    context = render_context(pairs)
    return run_phase(
        PhaseInvocation(
            phase="write",
            system_prompt=load_system_prompt("write"),
            user_prompt=f"Implement {subject} according to the workflow instructions.\n\n{context}",
            log_path=command_log_path("write", plan_dir or commands_home / "logs"),
            plan_dir=plan_dir,
        )
    )


# --- Orca handoff -------------------------------------------------------------

# Keep agent credentials out of Orca subprocesses.
_ORCA_STRIPPED_PREFIXES = ("CLAUDE_", "ANTHROPIC_", "LITELLM_", "PI_")
_HANDOFF_SETTINGS = (
    "CLAUDE_WRITE_MODEL",
    "CLAUDE_WRITE_EFFORT",
    "CLAUDE_DELEGATE_MODEL",
    "CLAUDE_DELEGATE_EFFORT",
    "CLAUDE_DELEGATE_ADVISOR",
    "CLAUDE_PERMISSION_MODE",
    "CLAUDE_AUTOCOMPACT",
    "CLAUDE_BIN",
    "CLAUDE_COMMANDS_FORCE_STREAM",
    "CLAUDE_COMMANDS_DEBUG",
    "ENABLE_TOOL_SEARCH",
)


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


def approved_plan_location(plan: Path, *, ticket: str | None) -> tuple[str, Path]:
    if plan.name != "plan.md":
        raise SystemExit(f"Select plan.md to implement an approved plan: {plan}")
    approved = plan.parent / ".approved"
    if not approved.is_file():
        raise SystemExit(f"Plan is not approved; missing {approved}")
    metadata_path = meta_path(plan.parent)
    meta = read_meta(metadata_path)
    recorded_ticket = meta.get("ticketId")
    if ticket is not None and recorded_ticket != ticket:
        raise SystemExit(
            f"Plan metadata ticket mismatch: expected {ticket}, found {recorded_ticket!r}"
        )
    if not isinstance(recorded_ticket, str) or not is_valid_ticket(recorded_ticket):
        raise SystemExit(f"Plan metadata has no valid ticketId: {metadata_path}")
    repo_root_value = meta.get("repoRoot")
    if not isinstance(repo_root_value, str) or not repo_root_value.strip():
        raise SystemExit(f"Plan metadata has no repoRoot: {metadata_path}")
    repo_root = Path(repo_root_value).expanduser().resolve()
    if not repo_root.is_dir():
        raise SystemExit(f"Plan repository no longer exists: {repo_root}")
    return recorded_ticket, repo_root


def spawn_handoff(ticket: str, *, runner_script: Path) -> int:
    """Start Claude in an Orca terminal at the repository recorded in the plan."""
    paths = plan_paths(ticket)
    plan = existing_plan(str(paths.plan))
    _, repo_root = approved_plan_location(plan, ticket=ticket)
    settings = [
        f"CLAUDE_COMMANDS_HOME={runner_script.parent}",
        f"AI_WORKFLOW_HOME={paths.workflow_home}",
        *(f"{name}={os.environ[name]}" for name in _HANDOFF_SETTINGS if name in os.environ),
    ]
    command = shlex.join(["env", *settings, sys.executable, str(runner_script), "write", "--plan", str(plan)])
    if run_orca(["status", "--json"]).returncode != 0:
        print("-> Orca is unavailable; run manually:")
        print(f"   {shlex.join(['cd', str(repo_root)])}")
        print(f"   {command}")
        return EXIT_ORCA_DOWN
    created = run_orca(
        [
            "terminal",
            "create",
            "--worktree",
            f"path:{repo_root}",
            "--title",
            f"claude-write: {ticket}",
            "--command",
            command,
            "--json",
        ]
    )
    if created.returncode:
        raise SystemExit(created.stderr.strip() or created.stdout.strip())
    print(f"-> Handoff started in {repo_root}")
    return 0


# --- status and implementation log ------------------------------------------


def status(args: argparse.Namespace) -> int:
    ticket = validate_ticket(args.ticket)
    paths = plan_paths(ticket)
    metadata: dict[str, Any] = read_meta(paths.meta) if paths.meta.is_file() else {}
    payload = {
        **paths.status_fields(),
        "repoRoot": metadata.get("repoRoot", str(paths.repo_root)),
        "branch": metadata.get("branch"),
        "hasPlan": paths.plan.is_file(),
        "hasHtml": paths.plan_html.is_file(),
        "approved": paths.approved.is_file(),
        "hasImplementationLog": paths.implementation_log.is_file(),
        "logs": [str(path) for path in sorted(paths.plan_dir.glob("claude-*.log"))],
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
    path = implementation_log_path(plan.parent)
    merge_implementation_log(path, updates)
    print(path)
    return 0
