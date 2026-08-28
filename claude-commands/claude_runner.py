#!/usr/bin/env python3
"""Claude Code workflow commands with persistent plans and Orca handoff."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

TICKET_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
TICKET_IN_TEXT_RE = re.compile(r"([A-Z][A-Z0-9]+-\d+)")
META_CORE_KEYS = frozenset({"ticketId", "repoRoot", "branch", "store", "updatedAt"})
EXIT_ORCA_DOWN = 3
WORKFLOW_USER_PROMPT = "Follow the workflow instructions and complete this task."
TRUTHY = {"1", "true", "yes"}
# Claude Code accepts `auto` or 100k-1M. The 100k floor compacts so aggressively that a
# session thrashes after its first file read, blocking input for minutes at a time.
AUTOCOMPACT_DEFAULT = "auto"
AUTOCOMPACT_MIN_TOKENS = 100_000
AUTOCOMPACT_MAX_TOKENS = 1_000_000
PERMISSION_MODES = {
    "acceptEdits",
    "auto",
    "bypassPermissions",
    "dontAsk",
    "manual",
    "plan",
}
# `auto` routes each call through the safety classifier, so research Bash commands stop
# prompting while deny rules still apply. `acceptEdits` covers edits but not Bash, which
# stalls a planning run on things like `find -exec`. Review stays read-only.
PERMISSION_MODE_DEFAULTS = {"plan": "auto", "write": "auto", "review": "plan"}


def commands_home() -> Path:
    configured = os.environ.get("CLAUDE_COMMANDS_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "claude-commands")


def workflow_home() -> Path:
    configured = os.environ.get("AI_WORKFLOW_HOME", "").strip()
    return Path(configured or Path.home() / "Documents" / "ai-commands" / "workflow")


def store_mode() -> str:
    return "shared"


def plan_dir(ticket: str) -> Path:
    return workflow_home() / "plans" / ticket


def plan_paths(ticket: str) -> dict[str, str]:
    directory = plan_dir(ticket).resolve()
    return {
        "ticketId": ticket,
        "planDir": str(directory),
        "planPath": str(directory / "plan.md"),
        "planHtmlPath": str(directory / "plan.html"),
        "approvedPath": str(directory / ".approved"),
        "metaPath": str(directory / "meta.json"),
        "implementationLogPath": str(directory / "implementation-log.json"),
        "repoRoot": str(Path.cwd().resolve()),
        "store": store_mode(),
    }


def current_branch() -> str:
    return subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()


def is_valid_ticket(ticket: str) -> bool:
    return bool(TICKET_RE.fullmatch(ticket))


def report_style_css() -> Path:
    return commands_home() / "report-style.css"


def ticket_from_plan_path(plan_path: str | Path) -> str | None:
    for part in Path(plan_path).resolve().parts:
        if is_valid_ticket(part):
            return part
    return None


def resolve_ticket(explicit: str | None, prompts: list[str]) -> str | None:
    if explicit and is_valid_ticket(explicit):
        return explicit
    for prompt in prompts:
        if is_valid_ticket(prompt):
            return prompt
        match = TICKET_IN_TEXT_RE.search(prompt)
        if match:
            return match.group(1)
    match = TICKET_IN_TEXT_RE.search(current_branch())
    return match.group(1) if match else None


def validate_ticket(ticket: str | None) -> str:
    if not ticket:
        raise SystemExit("A ticket ID is required (for example, LOAN-12345).")
    if not is_valid_ticket(ticket):
        raise SystemExit(f"Invalid ticket ID: {ticket!r}")
    return ticket


@dataclass(frozen=True)
class PlanInputs:
    ticket: str | None
    prompts: list[str]
    ticket_inferred: bool = False


def read_stdin() -> str | None:
    if sys.stdin.isatty():
        return None
    text = sys.stdin.read()
    return text if text.strip() else None


def resolve_plan_inputs(
    *,
    explicit_ticket: str | None,
    positional: list[str],
    prompt_file: str | None = None,
    stdin_text: str | None = None,
) -> PlanInputs:
    prompts = list(positional)
    if prompt_file:
        path = Path(prompt_file)
        if not path.is_file():
            raise ValueError(f"prompt file not found: {prompt_file}")
        prompts.append(path.read_text(encoding="utf-8"))

    ticket = (explicit_ticket or "").strip() or None
    if ticket and not is_valid_ticket(ticket):
        raise ValueError(
            f"'{ticket}' is not a valid ticket id (expected LOAN-12345). "
            "Use --ticket LOAN-12345 or include a Jira browse URL in the prompt."
        )

    if not ticket and len(prompts) == 1 and is_valid_ticket(prompts[0]):
        ticket = prompts[0]
        prompts = []

    if stdin_text is not None and stdin_text.strip():
        prompts = prompts + [stdin_text] if prompts else [stdin_text]

    ticket_inferred = False
    if not ticket:
        ticket = resolve_ticket(None, prompts)
        if ticket:
            ticket_inferred = True

    return PlanInputs(ticket=ticket, prompts=prompts, ticket_inferred=ticket_inferred)


def write_meta(paths: dict[str, str]) -> None:
    path = Path(paths["metaPath"])
    implementation_log = Path(paths["implementationLogPath"])
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (json.JSONDecodeError, OSError):
            pass
    extras = {key: value for key, value in existing.items() if key not in META_CORE_KEYS}
    if extras:
        merge_log(implementation_log, extras)
    payload = {
        "ticketId": paths["ticketId"],
        "repoRoot": paths["repoRoot"],
        "branch": current_branch(),
        "store": paths["store"],
        "updatedAt": time.time(),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def merge_log(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (json.JSONDecodeError, OSError):
            pass
    merged = existing | updates
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return merged


def read_meta(paths: dict[str, str]) -> dict[str, Any]:
    path = Path(paths["metaPath"])
    if not path.is_file():
        raise SystemExit(f"Plan metadata not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"Invalid plan metadata at {path}: {error}") from error
    if not isinstance(payload, dict):
        raise SystemExit(f"Invalid plan metadata at {path}: expected an object")
    return payload


def read_prompt(name: str) -> str:
    path = commands_home() / "prompts" / name
    if not path.is_file():
        raise SystemExit(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8")


def read_house_rules(name: str) -> str:
    path = workflow_home() / "house-rules" / f"{name}.md"
    if not path.is_file():
        raise SystemExit(f"Shared house rules not found: {path}")
    return path.read_text(encoding="utf-8")


def render_workflow_prompt(name: str, values: dict[str, str]) -> str:
    return f"{read_house_rules(name).rstrip()}\n\n{render(f'{name}.md.tpl', values).lstrip()}"


def render(name: str, values: dict[str, str]) -> str:
    text = read_prompt(name)
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    unresolved = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if unresolved:
        raise SystemExit(f"Unresolved prompt variables: {', '.join(unresolved)}")
    return text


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


def positional_prompts(args: argparse.Namespace) -> list[str]:
    explicit = list(getattr(args, "prompt_options", []) or [])
    positional = list(getattr(args, "prompts", []) or [])
    return [*explicit, *positional]


def use_stream_mode() -> bool:
    forced = os.environ.get("CLAUDE_COMMANDS_FORCE_STREAM", "").lower()
    return forced in TRUTHY or not sys.stdout.isatty()


def claude_environment(*, enable_agent_teams: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("ENABLE_TOOL_SEARCH", "auto:5")
    # Pin the flag so a leftover shell export cannot leak into write/review.
    env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1" if enable_agent_teams else "0"
    return env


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


def render_stream_event(
    event: dict[str, Any],
    state: dict[str, bool],
    log: TextIO | None,
) -> None:
    event_type = event.get("type")
    if event_type == "system" and event.get("subtype") == "init":
        emit(f"-> Claude started ({event.get('model', 'unknown')})", log)
        return
    if event_type == "stream_event":
        inner = event.get("event") or {}
        if inner.get("type") == "content_block_start":
            block = inner.get("content_block") or {}
            if block.get("type") == "tool_use":
                emit(f"\n-> Tool: {block.get('name', 'unknown')}", log)
        elif inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta":
                emit(delta.get("text", ""), log, end="")
                state["text_streamed"] = True
        return
    if event_type == "result":
        result = event.get("result")
        if result and not event.get("is_error") and not state.get("text_streamed"):
            emit(str(result), log)
        cost = event.get("total_cost_usd")
        usage = event.get("usage") or {}
        details = []
        if cost is not None:
            details.append(f"${cost:.4f}")
        if usage.get("input_tokens") is not None:
            details.append(f"in={usage['input_tokens']}")
        if usage.get("output_tokens") is not None:
            details.append(f"out={usage['output_tokens']}")
        suffix = f" ({', '.join(details)})" if details else ""
        emit(f"\n-> Claude finished{suffix}", log)


def build_claude_argv(
    *,
    binary: str,
    model: str,
    effort: str,
    permission_mode: str,
    system_prompt: str,
    user_prompt: str,
    autocompact: str,
    additional_dirs: list[str] | None = None,
    stream: bool = False,
) -> list[str]:
    argv = [
        binary,
        "--model",
        model,
        "--effort",
        effort,
        "--permission-mode",
        permission_mode,
        "--autocompact",
        autocompact,
    ]
    for directory in additional_dirs or []:
        argv.extend(["--add-dir", directory])
    if stream:
        argv.extend(
            ["--print", "--output-format", "stream-json", "--include-partial-messages"]
        )
    # --add-dir is variadic, so it swallows any bare argument that follows it. The
    # positional prompt must stay behind a single-value flag or Claude Code starts
    # with an empty input box.
    argv.extend(["--append-system-prompt", system_prompt, user_prompt])
    return argv


def debug_argv(command: list[str]) -> None:
    if os.environ.get("CLAUDE_COMMANDS_DEBUG", "").lower() not in TRUTHY:
        return
    parts = [
        f"<system-prompt:{len(arg)}-chars>"
        if index and command[index - 1] == "--append-system-prompt"
        else arg
        for index, arg in enumerate(command)
    ]
    print("-> argv: " + " ".join(shlex.quote(part) for part in parts), file=sys.stderr)


def validate_autocompact(value: str) -> str:
    normalized = value.strip().lower()
    if normalized == "auto":
        return normalized
    match = re.fullmatch(r"(\d+)([km])", normalized)
    if match:
        scale = 1_000 if match.group(2) == "k" else 1_000_000
        tokens = int(match.group(1)) * scale
        if AUTOCOMPACT_MIN_TOKENS <= tokens <= AUTOCOMPACT_MAX_TOKENS:
            return normalized
    raise SystemExit(
        f"Invalid autocompact window {value!r}. Use 'auto', or a size from "
        "100k to 1m, matching `claude --autocompact`."
    )


def permission_mode(command: str) -> str:
    value = (
        os.environ.get("CLAUDE_PERMISSION_MODE", "").strip()
        or PERMISSION_MODE_DEFAULTS[command]
    )
    if value not in PERMISSION_MODES:
        raise SystemExit(
            f"Invalid permission mode {value!r}. Choose one of: "
            f"{', '.join(sorted(PERMISSION_MODES))}."
        )
    return value


def autocompact_window() -> str:
    override = os.environ.get("CLAUDE_AUTOCOMPACT", "").strip()
    return validate_autocompact(override or AUTOCOMPACT_DEFAULT)


def command_log_path(kind: str, directory: str | Path | None = None) -> Path:
    root = Path(directory) if directory else commands_home() / "logs"
    return root / f"claude-{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.log"


def run_interactive(command: list[str], env: dict[str, str]) -> int:
    # Claude Code's TUI only attaches its keyboard handler to a read-write terminal
    # descriptor. Inheriting our own stdin gives it the same fd zsh gave us, which is
    # what a bare `claude` invocation gets. Reopening /dev/tty read-only produced a
    # session that rendered but ignored every keypress, so permission prompts could
    # never be answered. Only reopen when our stdin was replaced by a pipe.
    if sys.stdin.isatty():
        return subprocess.run(command, env=env, check=False).returncode
    try:
        tty = open("/dev/tty", "r+")
    except OSError as error:
        raise SystemExit(
            "Interactive Claude Code needs a terminal, but stdin is not a TTY and "
            f"/dev/tty could not be opened: {error}"
        ) from error
    with tty:
        return subprocess.run(command, stdin=tty, env=env, check=False).returncode


def run_claude(
    *,
    prompt: str,
    model: str,
    effort: str,
    permission_mode: str,
    log_path: Path | None = None,
    additional_dirs: list[str] | None = None,
    enable_agent_teams: bool = False,
    user_prompt: str = WORKFLOW_USER_PROMPT,
) -> int:
    stream = use_stream_mode()
    command = build_claude_argv(
        binary=os.environ.get("CLAUDE_BIN", "claude"),
        model=model,
        effort=effort,
        permission_mode=permission_mode,
        system_prompt=prompt,
        user_prompt=user_prompt,
        autocompact=autocompact_window(),
        additional_dirs=additional_dirs,
        stream=stream,
    )
    debug_argv(command)
    env = claude_environment(enable_agent_teams=enable_agent_teams)
    if not stream:
        teams = "agent-teams" if enable_agent_teams else "single-session"
        print(
            f"-> Interactive Claude Code ({model}, effort={effort}, "
            f"mode={permission_mode}, {teams})"
        )
        return run_interactive(command, env)

    log: TextIO | None = None
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log = log_path.open("a", encoding="utf-8")
        log.write(f"\n--- claude run {datetime.now().isoformat()} ---\n")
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
        name="claude-stderr-drain",
        daemon=True,
    )
    stderr_thread.start()
    state: dict[str, bool] = {}
    try:
        for line in process.stdout:
            try:
                render_stream_event(json.loads(line), state, log)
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


def run_plan(args: argparse.Namespace) -> int:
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
    prompts = inputs.prompts
    paths = plan_paths(ticket)
    approved = Path(paths["approvedPath"])
    if approved.exists() and not args.replan:
        print(f"-> Approved plan already exists: {paths['planPath']}")
        return run_handoff_for(ticket) if not args.no_handoff else 0
    if args.replan:
        approved.unlink(missing_ok=True)
    write_meta(paths)
    values = {
        **paths,
        "commandsHome": str(commands_home()),
        "reportStyleCss": str(report_style_css()),
        "userRequest": "\n\n".join(prompts) or f"Research and plan {ticket}.",
    }
    prompt = render_workflow_prompt("plan", values)
    log_path = command_log_path("plan", paths["planDir"])
    code = run_claude(
        prompt=prompt,
        model=os.environ.get("CLAUDE_PLAN_MODEL", "sonnet"),
        effort=os.environ.get("CLAUDE_PLAN_EFFORT", "high"),
        permission_mode=permission_mode("plan"),
        log_path=log_path,
        additional_dirs=[paths["planDir"]],
        enable_agent_teams=True,
        user_prompt=f"Plan {ticket} according to the workflow instructions.",
    )
    if code == 0 and approved.is_file() and not args.no_handoff:
        return run_handoff_for(ticket)
    if code == 0 and not approved.is_file():
        print(f"-> Awaiting approval marker: {approved}")
    return code


def run_write(args: argparse.Namespace) -> int:
    prompts = read_user_prompts(args)
    ticket: str | None = None
    values = {
        "planPath": "",
        "planDir": "",
        "implementationLogPath": "",
        "metaPath": "",
        "commandsHome": str(commands_home()),
        "userRequest": "\n\n".join(prompts) or "Implement the requested change.",
    }
    if getattr(args, "plan", None):
        plan = Path(args.plan).expanduser().resolve()
        if not plan.is_file():
            raise SystemExit(f"Plan not found: {plan}")
        ticket = ticket_from_plan_path(plan)
        values |= {
            "planPath": str(plan),
            "planDir": str(plan.parent),
            "implementationLogPath": str(plan.parent / "implementation-log.json"),
            "metaPath": str(plan.parent / "meta.json"),
            "userRequest": "\n\n".join(prompts) or f"Implement the approved plan at {plan}.",
        }
    prompt = render_workflow_prompt("write", values)
    return run_claude(
        prompt=prompt,
        model=os.environ.get("CLAUDE_WRITE_MODEL", "sonnet"),
        effort=os.environ.get("CLAUDE_WRITE_EFFORT", "medium"),
        permission_mode=permission_mode("write"),
        log_path=command_log_path(
            "write",
            values["planDir"] or None,
        ),
        additional_dirs=[values["planDir"]] if values["planDir"] else None,
        user_prompt=(
            f"Implement {ticket} according to the workflow instructions."
            if ticket
            else "Implement the request according to the workflow instructions."
        ),
    )


def run_review(args: argparse.Namespace) -> int:
    prompts = read_user_prompts(args)
    plan_path = ""
    if getattr(args, "plan", None):
        plan = Path(args.plan).expanduser().resolve()
        if not plan.is_file():
            raise SystemExit(f"Plan not found: {plan}")
        plan_path = str(plan)
    prompt = render_workflow_prompt(
        "review",
        {
            "userRequest": "\n\n".join(prompts) or "Review the current branch changes.",
            "planPath": plan_path,
        },
    )
    return run_claude(
        prompt=prompt,
        model=os.environ.get("CLAUDE_REVIEW_MODEL", "opus"),
        effort=os.environ.get("CLAUDE_REVIEW_EFFORT", "high"),
        permission_mode=permission_mode("review"),
        log_path=command_log_path(
            "review",
            Path(plan_path).parent if plan_path else None,
        ),
        additional_dirs=[str(Path(plan_path).parent)] if plan_path else None,
        user_prompt="Review the current branch according to the workflow instructions.",
    )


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


def run_handoff_for(ticket: str, *, runner: str = "claude") -> int:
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
            f"Plan metadata ticket mismatch: expected {ticket}, "
            f"found {meta.get('ticketId')!r}"
        )
    repo_root_value = meta.get("repoRoot")
    if not isinstance(repo_root_value, str) or not repo_root_value.strip():
        raise SystemExit(f"Plan metadata has no repoRoot: {paths['metaPath']}")
    repo_root = Path(repo_root_value).expanduser().resolve()
    if not repo_root.is_dir():
        raise SystemExit(f"Plan repository no longer exists: {repo_root}")
    if runner not in {"agent", "claude"}:
        raise SystemExit(f"Unknown write runner: {runner}")
    write_command = f"{runner}-write"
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


def run_handoff(args: argparse.Namespace) -> int:
    return run_handoff_for(
        validate_ticket(resolve_ticket(args.ticket, [])),
        runner=args.runner,
    )


def run_status(args: argparse.Namespace) -> int:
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
        "logs": [str(path) for path in sorted(Path(paths["planDir"]).glob("claude-*.log"))],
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
    plan = Path(args.plan).expanduser().resolve()
    if not plan.is_file():
        raise SystemExit(f"Plan not found: {plan}")
    try:
        updates = json.loads(args.json)
    except json.JSONDecodeError as error:
        raise SystemExit(f"Invalid JSON: {error}") from error
    if not isinstance(updates, dict):
        raise SystemExit("--json must contain an object")
    path = plan.parent / "implementation-log.json"
    merge_log(path, updates)
    print(path)
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="claude-commands")
    commands = root.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan")
    plan.add_argument("--ticket")
    plan.add_argument("--prompt-file")
    plan.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        help="Prompt text; use --prompt=-text when it begins with a dash",
    )
    plan.add_argument("--no-handoff", action="store_true")
    plan.add_argument("--replan", action="store_true")
    plan.add_argument("prompts", nargs="*")
    plan.set_defaults(run=run_plan)

    write = commands.add_parser("write")
    write.add_argument("--plan")
    write.add_argument("--prompt-file")
    write.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        help="Prompt text; use --prompt=-text when it begins with a dash",
    )
    write.add_argument("prompts", nargs="*")
    write.set_defaults(run=run_write)

    review = commands.add_parser("review")
    review.add_argument("--plan")
    review.add_argument("--prompt-file")
    review.add_argument(
        "--prompt",
        dest="prompt_options",
        action="append",
        default=[],
        help="Prompt text; use --prompt=-text when it begins with a dash",
    )
    review.add_argument("prompts", nargs="*")
    review.set_defaults(run=run_review)

    handoff = commands.add_parser("handoff")
    handoff.add_argument("--runner", choices=("agent", "claude"), default="claude")
    handoff.add_argument("ticket", nargs="?")
    handoff.set_defaults(run=run_handoff)

    status = commands.add_parser("status")
    status.add_argument("ticket")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=run_status)

    patch = commands.add_parser("patch-log")
    patch.add_argument("--plan", required=True)
    patch.add_argument("--json", required=True)
    patch.set_defaults(run=patch_log)
    return root


def main() -> int:
    args = parser().parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
