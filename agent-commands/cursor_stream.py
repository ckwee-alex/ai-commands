#!/usr/bin/env python3
"""Run cursor-agent with live terminal output via stream-json."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO


def compact_mode() -> bool:
    return os.environ.get("AGENT_COMMANDS_STREAM_COMPACT", "").strip() in {"1", "true", "yes"}


def raw_mode() -> bool:
    return os.environ.get("AGENT_COMMANDS_STREAM_RAW", "").strip() in {"1", "true", "yes"}


def log_path() -> Path | None:
    path = os.environ.get("AGENT_COMMANDS_STREAM_LOG", "").strip()
    return Path(path) if path else None


def emit(line: str = "", *, log_file: TextIO | None, end: str = "\n") -> None:
    print(line, end=end, flush=True)
    if log_file is not None:
        log_file.write(line + end)


def emit_chunk(chunk: str, *, log_file: TextIO | None) -> None:
    print(chunk, end="", flush=True)
    if log_file is not None:
        log_file.write(chunk)
        log_file.flush()


def tool_label(tool_call: dict[str, Any]) -> str:
    shell = tool_call.get("shellToolCall")
    if shell:
        args = shell.get("args") or {}
        command = (args.get("command") or "").strip()
        description = (args.get("description") or shell.get("description") or "").strip()
        if command and description and description != command:
            return f"shell — {command} ({description})"
        return f"shell — {command or description or 'command'}"
    for key, value in tool_call.items():
        if key.endswith("ToolCall") and isinstance(value, dict):
            name = key.replace("ToolCall", "")
            return name or key
    return "tool"


def shell_result(tool_call: dict[str, Any]) -> dict[str, Any]:
    shell = tool_call.get("shellToolCall") or {}
    return shell.get("result") or {}


def render_event(event: dict[str, Any], state: dict[str, Any], log_file: TextIO | None) -> None:
    if raw_mode():
        emit(json.dumps(event), log_file=log_file)
        return

    etype = event.get("type")

    if etype == "system" and event.get("subtype") == "init":
        model = event.get("model") or "unknown"
        cwd = event.get("cwd") or ""
        emit(f"-> Agent started ({model}) cwd={cwd}", log_file=log_file)
        return

    if etype == "thinking" and event.get("subtype") == "delta":
        text = event.get("text") or ""
        if compact_mode():
            if not state.get("thinking_shown"):
                emit("-> Thinking...", log_file=log_file)
                state["thinking_shown"] = True
            return
        if text:
            emit_chunk(text, log_file=log_file)
        return

    if etype == "thinking" and event.get("subtype") == "completed":
        if not compact_mode():
            emit("", log_file=log_file)
        state["thinking_shown"] = False
        return

    if etype == "tool_call" and event.get("subtype") == "started":
        tool_call = event.get("tool_call") or {}
        emit(f"-> Tool started: {tool_label(tool_call)}", log_file=log_file)
        state["thinking_shown"] = False
        return

    if etype == "tool_call" and event.get("subtype") == "completed":
        tool_call = event.get("tool_call") or {}
        emit(f"-> Tool completed: {tool_label(tool_call)}", log_file=log_file)
        result = shell_result(tool_call)
        success = result.get("success") or {}
        failure = result.get("failure") or result.get("error") or {}
        stdout = (success.get("stdout") or failure.get("stdout") or "").rstrip()
        stderr = (success.get("stderr") or failure.get("stderr") or "").rstrip()
        exit_code = success.get("exitCode")
        if exit_code is not None:
            emit(f"   exit_code={exit_code}", log_file=log_file)
        if stdout:
            if compact_mode():
                lines = stdout.splitlines()
                preview = "\n".join(lines[:10])
                if len(lines) > 10:
                    preview += f"\n... ({len(lines) - 10} more lines)"
                emit(preview, log_file=log_file)
            else:
                emit(stdout, log_file=log_file)
        if stderr:
            emit(f"[stderr]\n{stderr}", log_file=log_file)
        if not shell_result(tool_call) and tool_call:
            emit(json.dumps(tool_call, indent=2), log_file=log_file)
        return

    if etype == "assistant":
        if compact_mode() and event.get("timestamp_ms") is None and state.get("streamed_assistant"):
            return
        message = event.get("message") or {}
        for block in message.get("content") or []:
            if block.get("type") == "text":
                text = block.get("text") or ""
                if text:
                    # stream assistant text without extra newlines between deltas
                    print(text, end="", flush=True)
                    if log_file is not None:
                        log_file.write(text)
                        log_file.flush()
                    state["streamed_assistant"] = True
        return

    if etype == "result":
        if event.get("is_error"):
            emit(f"\n-> Agent error: {event.get('result') or event}", log_file=log_file)
        else:
            duration = event.get("duration_ms")
            suffix = f" ({duration}ms)" if duration else ""
            emit(f"\n-> Agent finished{suffix}", log_file=log_file)
        state["streamed_assistant"] = False
        state["thinking_shown"] = False
        return

    if etype == "user":
        return

  # fallback: show any unhandled event types in full
    emit(json.dumps(event), log_file=log_file)


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: cursor_stream.py [--] <cursor-agent args...>", file=sys.stderr)
        return 2

    args = sys.argv[1:]
    if args[0] == "--":
        args = args[1:]

    cursor_agent = os.environ.get("CURSOR_AGENT_BIN") or "cursor-agent"
    cmd = [
        cursor_agent,
        "--print",
        "--output-format",
        "stream-json",
        "--stream-partial-output",
        *args,
    ]

    log_file: TextIO | None = None
    path = log_path()
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        log_file = path.open("a", encoding="utf-8")
        log_file.write(f"\n--- agent run {datetime.now().isoformat()} ---\n")
        log_file.flush()
        emit(f"-> Logging full output to {path}", log_file=None)

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None

    state: dict[str, Any] = {}
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                emit(line, log_file=log_file)
                continue
            render_event(event, state, log_file)
    finally:
        if log_file is not None:
            log_file.close()

    stderr = proc.stderr.read() if proc.stderr else ""
    code = proc.wait()
    if stderr.strip():
        emit(stderr.strip(), log_file=None)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
