#!/usr/bin/env python3
"""Behavioral tests for the Claude Enterprise adapter: argv, session knobs, env pinning."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from claude_runner import (
    PERMISSION_MODE_DEFAULTS,
    PERMISSION_MODES,
    REVIEW_EVIDENCE,
    adapter,
    autocompact_window,
    build_claude_argv,
    claude_environment,
    commands_home,
    parser,
    permission_mode,
    run_claude,
    run_handoff_for,
    run_review,
    run_write,
)
from workflow.plan_store import plan_dir, report_style_css, store_mode, workflow_home
from workflow.prompt_render import render_system_prompt, system_prompts_dir
from workflow.runner_common import command_log_path, run_interactive
from workflow.testing import approved_plan, rewrite_meta

VARIADIC_FLAGS = {"--add-dir", "--allowedTools", "--disallowedTools", "--betas"}
SHARED_WORKFLOW_HOME = Path(__file__).resolve().parent.parent / "workflow"
CLAUDE_ADAPTER_HOME = Path(__file__).resolve().parent
ADAPTER_ENV = {
    "AI_WORKFLOW_HOME": str(SHARED_WORKFLOW_HOME),
    "CLAUDE_COMMANDS_HOME": str(CLAUDE_ADAPTER_HOME),
}


class ClaudeArgvTests(unittest.TestCase):
    def argv(self, **overrides: object) -> list[str]:
        kwargs: dict[str, object] = {
            "binary": "claude",
            "model": "sonnet",
            "effort": "high",
            "permission_mode": "acceptEdits",
            "system_prompt": "SYSTEM",
            "user_prompt": "USER",
            "autocompact": "auto",
            "additional_dirs": ["/tmp/plans/LOAN-1"],
        }
        kwargs.update(overrides)
        return build_claude_argv(**kwargs)  # type: ignore[arg-type]

    def test_prompt_is_last_and_shielded_from_variadic_flags(self) -> None:
        for stream in (False, True):
            with self.subTest(stream=stream):
                argv = self.argv(stream=stream)
                self.assertEqual(argv[-1], "USER")
                self.assertEqual(argv[-3], "--append-system-prompt")
                self.assertNotIn(argv[-3], VARIADIC_FLAGS)

    def test_no_variadic_flag_precedes_the_prompt_value(self) -> None:
        for stream in (False, True):
            with self.subTest(stream=stream):
                argv = self.argv(stream=stream)
                for index, arg in enumerate(argv):
                    if arg in VARIADIC_FLAGS:
                        self.assertLess(
                            index + 1,
                            len(argv) - 1,
                            f"{arg} would swallow the positional prompt",
                        )

    def test_stream_mode_adds_print_flags(self) -> None:
        argv = self.argv(stream=True)
        self.assertIn("--print", argv)
        self.assertIn("--include-partial-messages", argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")

    def test_interactive_mode_omits_print_flags(self) -> None:
        argv = self.argv(stream=False)
        self.assertNotIn("--print", argv)
        self.assertNotIn("--output-format", argv)

    def test_multiple_additional_dirs_each_get_their_own_flag(self) -> None:
        argv = self.argv(additional_dirs=["/a", "/b"])
        self.assertEqual(argv.count("--add-dir"), 2)
        self.assertEqual(argv[argv.index("/a") - 1], "--add-dir")
        self.assertEqual(argv[argv.index("/b") - 1], "--add-dir")

    def test_no_additional_dirs(self) -> None:
        argv = self.argv(additional_dirs=None)
        self.assertNotIn("--add-dir", argv)
        self.assertEqual(argv[-1], "USER")

    def test_core_flags_present(self) -> None:
        argv = self.argv()
        self.assertEqual(argv[0], "claude")
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(argv[argv.index("--autocompact") + 1], "auto")
        self.assertEqual(argv[argv.index("--append-system-prompt") + 1], "SYSTEM")


class PermissionModeTests(unittest.TestCase):
    def test_plan_and_write_use_auto_review_stays_read_only(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_PERMISSION_MODE", None)
            self.assertEqual(permission_mode("plan"), "auto")
            self.assertEqual(permission_mode("write"), "auto")
            self.assertEqual(permission_mode("review"), "plan")

    def test_env_override_applies_to_every_command(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_PERMISSION_MODE": "acceptEdits"}):
            for command in ("plan", "write", "review"):
                with self.subTest(command=command):
                    self.assertEqual(permission_mode(command), "acceptEdits")

    def test_unknown_mode_fails_fast(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_PERMISSION_MODE": "yolo"}):
            with self.assertRaisesRegex(SystemExit, "Invalid permission mode"):
                permission_mode("plan")

    def test_every_default_is_a_mode_the_cli_accepts(self) -> None:
        for command, mode in PERMISSION_MODE_DEFAULTS.items():
            with self.subTest(command=command):
                self.assertIn(mode, PERMISSION_MODES)


class AutocompactTests(unittest.TestCase):
    def test_defaults_to_auto_for_every_command(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_AUTOCOMPACT", None)
            self.assertEqual(autocompact_window(), "auto")

    def test_env_override_is_honored_and_normalized(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_AUTOCOMPACT": " 500K "}):
            self.assertEqual(autocompact_window(), "500k")

    def test_boundary_values_are_accepted(self) -> None:
        for value in ("100k", "1000k", "1m", "auto"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"CLAUDE_AUTOCOMPACT": value}):
                    self.assertEqual(autocompact_window(), value)

    def test_out_of_range_and_malformed_values_fail_fast(self) -> None:
        for value in ("50k", "2m", "0", "lots", "100"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"CLAUDE_AUTOCOMPACT": value}):
                    with self.assertRaisesRegex(SystemExit, "Invalid autocompact"):
                        autocompact_window()

    def test_run_claude_passes_resolved_window_to_argv(self) -> None:
        with (
            patch.dict(os.environ, {"CLAUDE_AUTOCOMPACT": "750k"}),
            patch("claude_runner.use_stream_mode", return_value=True),
            patch("workflow.runner_common.subprocess.Popen", side_effect=RuntimeError("stop")),
            patch("claude_runner.build_claude_argv", return_value=["claude"]) as build,
        ):
            with self.assertRaises(RuntimeError):
                run_claude(
                    prompt="SYSTEM",
                    model="sonnet",
                    effort="high",
                    permission_mode="acceptEdits",
                )
        self.assertEqual(build.call_args.kwargs["autocompact"], "750k")


class InteractiveStdinTests(unittest.TestCase):
    COMMON = "workflow.runner_common"

    def test_tty_stdin_is_inherited_not_reopened(self) -> None:
        process = MagicMock()
        process.wait.return_value = 0
        with (
            patch(f"{self.COMMON}.sys.stdin") as stdin,
            patch(f"{self.COMMON}.subprocess.Popen", return_value=process) as popen,
            patch(f"{self.COMMON}.open") as opener,
        ):
            stdin.isatty.return_value = True
            self.assertEqual(run_interactive(["claude"], {}, harness_label="Claude Code"), 0)
        opener.assert_not_called()
        self.assertIsNone(popen.call_args.kwargs["stdin"])

    def test_piped_stdin_reopens_tty_read_write(self) -> None:
        process = MagicMock()
        process.wait.return_value = 0
        with tempfile.TemporaryDirectory() as tmp:
            stand_in = Path(tmp) / "tty"
            stand_in.write_text("", encoding="utf-8")
            opened: list[str] = []

            def fake_open(path: str, mode: str = "r"):
                opened.append(mode)
                return stand_in.open(mode)

            with (
                patch(f"{self.COMMON}.sys.stdin") as stdin,
                patch(f"{self.COMMON}.subprocess.Popen", return_value=process) as popen,
                patch(f"{self.COMMON}.open", side_effect=fake_open),
            ):
                stdin.isatty.return_value = False
                self.assertEqual(run_interactive(["claude"], {}, harness_label="Claude Code"), 0)
            self.assertEqual(opened, ["r+"])
            self.assertIsNotNone(popen.call_args.kwargs["stdin"])

    def test_missing_controlling_terminal_fails_clearly(self) -> None:
        with (
            patch(f"{self.COMMON}.sys.stdin") as stdin,
            patch(f"{self.COMMON}.open", side_effect=OSError("no such device")),
        ):
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(SystemExit, "Claude Code needs a terminal"):
                run_interactive(["claude"], {}, harness_label="Claude Code")


class StreamProcessTests(unittest.TestCase):
    def test_large_stderr_is_drained_without_deadlock_and_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-claude"
            script.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "sys.stderr.write('warning-' * 32768)\n"
                "sys.stderr.flush()\n"
                "print(json.dumps({'type': 'result', 'result': 'done', "
                "'is_error': False}))\n",
                encoding="utf-8",
            )
            script.chmod(0o755)
            log_path = Path(tmp) / "run.log"
            stdout = StringIO()
            stderr = StringIO()
            with (
                patch.dict(os.environ, {"CLAUDE_BIN": str(script)}),
                patch("claude_runner.use_stream_mode", return_value=True),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                code = run_claude(
                    prompt="SYSTEM",
                    model="sonnet",
                    effort="high",
                    permission_mode="acceptEdits",
                    log_path=log_path,
                )
            self.assertEqual(code, 0)
            self.assertIn("Claude finished", stdout.getvalue())
            self.assertGreater(len(stderr.getvalue()), 64 * 1024)
            self.assertIn("warning-warning-", log_path.read_text(encoding="utf-8"))


class EnvPinningTests(unittest.TestCase):
    def test_agent_teams_pinned_off_even_if_shell_exported(self) -> None:
        # No phase uses Agent Teams; the shared plan template has no teammate
        # guardrails, so a shell export must not be able to switch them on.
        with patch.dict(os.environ, {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}, clear=False):
            env = claude_environment()
        self.assertEqual(env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"], "0")

    def test_agent_teams_pinned_off_when_shell_has_no_opinion(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS", None)
            env = claude_environment()
        self.assertEqual(env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"], "0")

    def test_tool_search_default(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ENABLE_TOOL_SEARCH", None)
            env = claude_environment()
        self.assertEqual(env["ENABLE_TOOL_SEARCH"], "auto:5")

    def test_litellm_and_pi_variables_are_stripped_from_child_env(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LITELLM_VIRTUAL_KEY": "sk-litellm-test-key",
                "LITELLM_BASE_URL": "https://litellm.internal.example.com",
                "PI_WRITE_MODEL": "litellm-claude-sonnet",
                "CLAUDE_WRITE_MODEL": "sonnet",
            },
            clear=False,
        ):
            env = claude_environment()
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertNotIn("LITELLM_BASE_URL", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertEqual(env["CLAUDE_WRITE_MODEL"], "sonnet")

    def test_commands_home_and_plan_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "CLAUDE_COMMANDS_HOME": tmp,
                    "AI_WORKFLOW_HOME": tmp,
                },
            ):
                self.assertEqual(commands_home(), Path(tmp))
                self.assertEqual(workflow_home(), Path(tmp))
                self.assertEqual(store_mode(), "shared")
                self.assertEqual(plan_dir("LOAN-1"), Path(tmp) / "plans" / "LOAN-1")
                self.assertEqual(report_style_css(), Path(tmp) / "report-style.css")

    def test_shared_system_prompts_render_with_adapter_values(self) -> None:
        values = {
            "userRequest": "implement it",
            "planPath": "",
            "planDir": "",
            "implementationLogPath": "",
            "metaPath": "",
            "patchLogCommand": "python3 claude_runner.py patch-log --plan '' --json '{}'",
        }
        with patch.dict(os.environ, ADAPTER_ENV):
            prompt = render_system_prompt("write", values)
            review = render_system_prompt(
                "review",
                {"userRequest": "review it", "planPath": "", "reviewEvidence": REVIEW_EVIDENCE},
            )
        self.assertIn("Invoke `/repo-convention-precedence`", prompt)
        self.assertIn("invoke `/create-tests`", prompt)
        self.assertIn("# Implementation", prompt)
        # Claude's `plan` permission mode still allows read-only Bash, so its review
        # is told to inspect the real diff.
        self.assertIn("Invoke `/code-review`", review)
        self.assertIn("gh stack view", review)


class SystemPromptSkillTests(unittest.TestCase):
    """Shared system prompts must not name skills the model cannot invoke."""

    SKILL_REF = re.compile(r"`/([a-z][a-z0-9-]*)`")
    # Named deliberately as human-invoked-only, never as an instruction to invoke.
    ALLOWED_MENTIONS = {"wayfinder"}

    def _skills_root(self) -> Path | None:
        for candidate in (Path.home() / ".claude" / "skills",):
            if candidate.is_dir():
                return candidate
        return None

    def test_system_prompts_reference_only_model_invocable_skills(self) -> None:
        root = self._skills_root()
        if root is None:
            self.skipTest("no personal skills directory on this machine")
        with patch.dict(os.environ, ADAPTER_ENV):
            templates = {
                name: (system_prompts_dir() / f"{name}.md.tpl").read_text(encoding="utf-8")
                for name in ("plan", "write", "review")
            }
        dead = []
        for phase, text in templates.items():
            for skill in sorted(set(self.SKILL_REF.findall(text))):
                if skill in self.ALLOWED_MENTIONS:
                    continue
                path = root / skill / "SKILL.md"
                if not path.is_file():
                    continue  # built-in or plugin skill, not a personal one
                if "disable-model-invocation: true" in path.read_text(encoding="utf-8"):
                    dead.append(f"{phase}.md.tpl -> /{skill}")
        self.assertEqual(dead, [], f"system prompts name skills the model cannot invoke: {dead}")


class ReportStyleTests(unittest.TestCase):
    def test_bundled_stylesheet_exists(self) -> None:
        with patch.dict(os.environ, ADAPTER_ENV):
            css = workflow_home() / "report-style.css"
            self.assertTrue(css.is_file(), f"missing bundled stylesheet: {css}")
            text = css.read_text(encoding="utf-8")
            self.assertIn("color-scheme: light", text)
            self.assertEqual(report_style_css().name, "report-style.css")
            self.assertEqual(report_style_css(), css)


class HandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "commands home"
        self.repo = self.home / "repo with spaces"
        self.repo.mkdir(parents=True)
        self.plan = approved_plan(self.home, "LOAN-901", repo=self.repo)
        self.env = patch.dict(
            os.environ,
            {"CLAUDE_COMMANDS_HOME": str(self.home), "AI_WORKFLOW_HOME": str(self.home)},
        )
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_handoff_targets_recorded_repo_and_uses_create_command(self) -> None:
        ok = subprocess.CompletedProcess([], 0, stdout='{"ok":true}', stderr="")
        with patch("workflow.runner_common.run_orca", side_effect=[ok, ok]) as run_orca:
            self.assertEqual(run_handoff_for("LOAN-901"), 0)

        self.assertEqual(run_orca.call_count, 2)
        create_args = run_orca.call_args_list[1].args[0]
        self.assertEqual(
            create_args[create_args.index("--worktree") + 1],
            f"path:{self.repo.resolve()}",
        )
        command = create_args[create_args.index("--command") + 1]
        self.assertEqual(
            shlex.split(command),
            ["claude-write", "--plan", str(self.plan.resolve())],
        )
        self.assertNotIn("send", create_args)

    def test_handoff_has_no_runner_selection(self) -> None:
        # Enterprise and LiteLLM credentials must never be selectable from the same
        # handoff path: run_handoff_for takes no runner argument at all.
        import inspect

        self.assertNotIn("runner", inspect.signature(run_handoff_for).parameters)

    def test_handoff_rejects_ticket_mismatched_metadata(self) -> None:
        rewrite_meta(self.plan, ticketId="LOAN-999")
        with self.assertRaisesRegex(SystemExit, "ticket mismatch"):
            run_handoff_for("LOAN-901")

    def test_status_reports_recorded_repo_not_callers_cwd(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            args = parser().parse_args(["status", "LOAN-901", "--json"])
            self.assertEqual(args.run(args), 0)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["repoRoot"], str(self.repo))
        self.assertEqual(payload["branch"], "main")


class CommandCallSiteTests(unittest.TestCase):
    def test_write_configures_log_and_descriptive_user_prompt(self) -> None:
        args = argparse.Namespace(
            prompts=["implement it"],
            prompt_options=[],
            prompt_file=None,
            plan=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "write.log"
            with (
                patch.dict(os.environ, ADAPTER_ENV),
                patch("workflow.runner_common.read_stdin", return_value=None),
                patch("workflow.runner_common.command_log_path", return_value=log_path),
                patch("claude_runner.run_claude", return_value=0) as run_claude_mock,
            ):
                self.assertEqual(run_write(args), 0)
            kwargs = run_claude_mock.call_args.kwargs
            self.assertEqual(kwargs["log_path"], log_path)
            self.assertEqual(kwargs["model"], "sonnet")
            self.assertEqual(kwargs["effort"], "medium")
            self.assertIsNone(kwargs["additional_dirs"])
            self.assertEqual(
                kwargs["user_prompt"],
                "Implement the request according to the workflow instructions.",
            )

    def test_review_configures_log_and_descriptive_user_prompt(self) -> None:
        args = argparse.Namespace(
            prompts=["review it"],
            prompt_options=[],
            prompt_file=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "review.log"
            with (
                patch.dict(os.environ, {**ADAPTER_ENV, "CLAUDE_REVIEW_MODEL": "opus-next"}),
                patch("workflow.runner_common.read_stdin", return_value=None),
                patch("workflow.runner_common.command_log_path", return_value=log_path),
                patch("claude_runner.run_claude", return_value=0) as run_claude_mock,
            ):
                self.assertEqual(run_review(args), 0)
            kwargs = run_claude_mock.call_args.kwargs
            self.assertEqual(kwargs["log_path"], log_path)
            self.assertEqual(kwargs["model"], "opus-next")
            self.assertEqual(kwargs["permission_mode"], "plan")
            self.assertEqual(
                kwargs["user_prompt"],
                "Review the current branch according to the workflow instructions.",
            )


class LogPathTests(unittest.TestCase):
    def test_default_logs_live_under_commands_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CLAUDE_COMMANDS_HOME": tmp}):
                path = command_log_path(adapter(), "review", None)
            self.assertEqual(path.parent, Path(tmp) / "logs")
            self.assertTrue(path.name.startswith("claude-review-"))

    def test_plan_logs_live_beside_the_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CLAUDE_COMMANDS_HOME": tmp}):
                path = command_log_path(adapter(), "plan", Path(tmp) / "plans" / "LOAN-1")
            self.assertEqual(path.parent, Path(tmp) / "plans" / "LOAN-1")
            self.assertTrue(path.name.startswith("claude-plan-"))


if __name__ == "__main__":
    unittest.main()
