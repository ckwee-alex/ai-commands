#!/usr/bin/env python3
"""Run agent-plan-status — dispatch to plan_status library."""

from __future__ import annotations

import sys

from plan_status import run_status


def main() -> int:
    return run_status(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
