#!/usr/bin/env python3
"""Behavioral tests for plan_store.resolve_plan_inputs (matches legacy zsh rules)."""

from __future__ import annotations

import unittest

from plan_store import PlanInputs, resolve_plan_inputs


class ResolvePlanInputsTests(unittest.TestCase):
    def test_explicit_ticket_with_stdin_prompt(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket="LOAN-100",
            positional=[],
            stdin_text="groom notes",
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-100", prompts=["groom notes"], ticket_inferred=False),
        )

    def test_lone_positional_ticket_plus_stdin(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["LOAN-200"],
            stdin_text="heredoc body",
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-200", prompts=["heredoc body"], ticket_inferred=False),
        )

    def test_lone_positional_ticket_no_stdin(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["LOAN-300"],
            stdin_text=None,
        )
        self.assertEqual(
            inputs,
            PlanInputs(ticket="LOAN-300", prompts=[], ticket_inferred=False),
        )

    def test_jira_url_in_prompt_infers_ticket(self) -> None:
        inputs = resolve_plan_inputs(
            explicit_ticket=None,
            positional=["https://moneylion.atlassian.net/browse/LOAN-400 notes"],
            stdin_text=None,
        )
        self.assertEqual(inputs.ticket, "LOAN-400")
        self.assertTrue(inputs.ticket_inferred)
        self.assertEqual(len(inputs.prompts), 1)

    def test_prompt_file_appended(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as tmp:
            tmp.write("file body")
            path = tmp.name
        try:
            inputs = resolve_plan_inputs(
                explicit_ticket="LOAN-500",
                positional=["arg prompt"],
                prompt_file=path,
            )
            self.assertEqual(inputs.prompts, ["arg prompt", "file body"])
        finally:
            Path(path).unlink(missing_ok=True)

    def test_missing_prompt_file(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            resolve_plan_inputs(
                explicit_ticket="LOAN-600",
                positional=[],
                prompt_file="/no/such/file.md",
            )
        self.assertIn("prompt file not found", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
