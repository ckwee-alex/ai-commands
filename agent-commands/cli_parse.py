#!/usr/bin/env python3
"""Unified CLI argument parsing for agent-commands shell functions."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


class ParseError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message


class CmdParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ParseError(message)


def _result(
    *,
    help_requested: bool = False,
    error: str | None = None,
    options: dict[str, Any] | None = None,
    prompts: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "help": help_requested,
        "error": error,
        "options": options or {},
        "prompts": prompts or [],
    }


def parse_plan(argv: list[str]) -> dict[str, Any]:
    parser = CmdParser(prog="agent-plan", add_help=False)
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--ticket", default="")
    parser.add_argument("--prompt-file", default="")
    parser.add_argument("--no-handoff", action="store_true")
    parser.add_argument("--replan", action="store_true")
    parser.add_argument("prompts", nargs="*")
    args = parser.parse_args(argv)
    if args.help:
        return _result(help_requested=True)
    return _result(
        options={
            "ticket": args.ticket,
            "promptFile": args.prompt_file,
            "noHandoff": args.no_handoff,
            "replan": args.replan,
        },
        prompts=list(args.prompts),
    )


def parse_handoff(argv: list[str]) -> dict[str, Any]:
    parser = CmdParser(prog="agent-handoff", add_help=False)
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("ticket", nargs="?", default="")
    args = parser.parse_args(argv)
    if args.help:
        return _result(help_requested=True)
    return _result(options={"ticket": args.ticket})


def parse_write(argv: list[str]) -> dict[str, Any]:
    parser = CmdParser(prog="agent-write", add_help=False)
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--plan", default="")
    parser.add_argument("prompts", nargs="*")
    args = parser.parse_args(argv)
    if args.help:
        return _result(help_requested=True)
    return _result(options={"plan": args.plan}, prompts=list(args.prompts))


def parse_review(argv: list[str]) -> dict[str, Any]:
    parser = CmdParser(prog="agent-review", add_help=False)
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("prompts", nargs="*")
    args = parser.parse_args(argv)
    if args.help:
        return _result(help_requested=True)
    return _result(prompts=list(args.prompts))


PARSERS = {
    "plan": parse_plan,
    "handoff": parse_handoff,
    "write": parse_write,
    "review": parse_review,
}


def parse_command(command: str, argv: list[str]) -> dict[str, Any]:
    if command not in PARSERS:
        raise SystemExit(f"unknown command schema: {command}")
    try:
        return PARSERS[command](argv)
    except ParseError as exc:
        return _result(error=exc.message)


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("usage: cli_parse.py <plan|handoff|write|review> [args...]")
    command = sys.argv[1]
    payload = parse_command(command, sys.argv[2:])
    print(json.dumps(payload, indent=2))
    # Parse errors travel in the payload; a non-zero exit here would short-circuit
    # the caller before it reports them.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
