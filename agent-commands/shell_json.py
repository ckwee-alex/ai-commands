#!/usr/bin/env python3
"""Shell seam — extract fields from agent-commands JSON payloads."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


def _load(raw: str) -> dict[str, Any]:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid json: {exc}") from exc


def cmd_yes(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    print("yes" if payload.get(args.key) else "no")
    return 0


def cmd_option(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    value = payload.get("options", {}).get(args.key, "")
    if value is True:
        print("yes")
    elif value is False:
        print("no")
    else:
        print(value)
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    print(payload["context"][args.field])
    return 0


def cmd_messages(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    for message in payload.get("messages", []):
        print(message)
    return 0


def cmd_prompt(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    print(payload["prompt"])
    return 0


def cmd_error(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    print(payload.get("error") or "")
    return 0


def cmd_prompts(args: argparse.Namespace) -> int:
    import shlex

    payload = _load(args.json)
    for prompt in payload.get("prompts", []):
        print(f"reply+=({shlex.quote(prompt)})")
    return 0


def cmd_field(args: argparse.Namespace) -> int:
    payload = _load(args.json)
    print(payload.get(args.key, ""))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract fields from agent-commands JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    p_yes = sub.add_parser("yes", help="print yes/no for a top-level boolean key")
    p_yes.add_argument("json")
    p_yes.add_argument("key")
    p_yes.set_defaults(func=cmd_yes)

    p_opt = sub.add_parser("option", help="print an options.* field")
    p_opt.add_argument("json")
    p_opt.add_argument("key")
    p_opt.set_defaults(func=cmd_option)

    p_ctx = sub.add_parser("context", help="print a context.* field")
    p_ctx.add_argument("json")
    p_ctx.add_argument("field")
    p_ctx.set_defaults(func=cmd_context)

    p_msg = sub.add_parser("messages", help="print lifecycle messages")
    p_msg.add_argument("json")
    p_msg.set_defaults(func=cmd_messages)

    p_pr = sub.add_parser("prompt", help="print lifecycle prompt")
    p_pr.add_argument("json")
    p_pr.set_defaults(func=cmd_prompt)

    p_err = sub.add_parser("error", help="print parse error field")
    p_err.add_argument("json")
    p_err.set_defaults(func=cmd_error)

    p_ps = sub.add_parser("prompts", help="print zsh reply+= lines for prompts")
    p_ps.add_argument("json")
    p_ps.set_defaults(func=cmd_prompts)

    p_fld = sub.add_parser("field", help="print a top-level field")
    p_fld.add_argument("json")
    p_fld.add_argument("key")
    p_fld.set_defaults(func=cmd_field)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
