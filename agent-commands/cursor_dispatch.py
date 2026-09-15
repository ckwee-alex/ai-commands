#!/usr/bin/env python3
"""Dispatch cursor-agent in interactive or stream mode."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from plan_store import commands_home


def use_stream_mode() -> bool:
    if os.environ.get("AGENT_COMMANDS_FORCE_STREAM", "").strip():
        return True
    return not (sys.stdout.isatty() and Path("/dev/tty").exists())


def run_cursor_agent(argv: list[str]) -> int:
    if use_stream_mode():
        script = commands_home() / "cursor_stream.py"
        return subprocess.run([sys.executable, str(script), "--", *argv]).returncode

    print("-> Interactive cursor-agent (type to steer; same as running cursor-agent directly)")
    cursor_agent = os.environ.get("CURSOR_AGENT_BIN") or "cursor-agent"
    with open("/dev/tty") as tty:
        return subprocess.run([cursor_agent, *argv], stdin=tty).returncode


def main() -> int:
    if not sys.argv[1:]:
        print("usage: cursor_dispatch.py <cursor-agent args...>", file=sys.stderr)
        return 2
    return run_cursor_agent(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
