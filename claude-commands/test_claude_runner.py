#!/usr/bin/env python3.15
"""Behavioral tests for Claude commands, session settings, and child processes."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from claude_runner import (
    PERMISSION_MODES,
    autocompact_window,
    build_claude_argv,
    claude_environment,
    delegate_agents,
    commands_home,
    parser,
    permission_mode,
    run_claude,
    run_write,
)
from workflow.plan_store import report_style_css, workflow_home
from workflow.prompt_render import load_system_prompt, system_prompts_dir
from workflow.plan_workflow import positional_prompts
from workflow.process_io import run_interactive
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


class DelegateTests(unittest.TestCase):
    def test_advisor_and_agents_are_emitted_only_when_given(self) -> None:
        base = dict(binary="claude", model="m", effort="medium", permission_mode="auto",
                    system_prompt="S", user_prompt="U", autocompact="auto")
        plain = build_claude_argv(**base)  # type: ignore[arg-type]
        self.assertNotIn("--advisor", plain)
        self.assertNotIn("--agents", plain)
        argv = build_claude_argv(**base, advisor="opus", agents={"a": {"model": "x"}})  # type: ignore[arg-type]
        self.assertEqual(argv[argv.index("--advisor") + 1], "opus")
        self.assertEqual(json.loads(argv[argv.index("--agents") + 1]), {"a": {"model": "x"}})
        self.assertEqual(argv[-1], "U")

    def test_delegate_agent_defaults_and_overrides(self) -> None:
        agent = delegate_agents("WRITE RULES")["implementer"]
        self.assertEqual((agent["model"], agent["effort"]), ("claude-sonnet-5-5", "medium"))
        with patch.dict(os.environ, {"CLAUDE_DELEGATE_MODEL": "sonnet", "CLAUDE_DELEGATE_EFFORT": "high"}):
            agent = delegate_agents("WRITE RULES")["implementer"]
        self.assertEqual((agent["model"], agent["effort"]), ("sonnet", "high"))

    def test_approved_plan_uses_a_subagent_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = approved_plan(Path(tmp), "LOAN-900", repo=Path.cwd())
            with (
                patch.dict(os.environ, {**ADAPTER_ENV, "CLAUDE_DELEGATE_ADVISOR": "opus"}),
                patch("workflow.plan_workflow.read_stdin", return_value=None),
                patch("claude_runner.run_claude", return_value=0) as run_claude_mock,
            ):
                for command in (
                    ["write", "--plan", str(plan), "go"],
                    ["delegate", "LOAN-900", "--plan", "other.md"],
                ):
                    with self.subTest(command=command):
                        with patch("claude_runner.plan_paths") as paths:
                            paths.return_value.plan = plan
                            args = parser().parse_args(command)
                            self.assertEqual(args.run(args), 0)
                        kwargs = run_claude_mock.call_args.kwargs
                        self.assertEqual(kwargs["advisor"], "opus")
                        self.assertIn("full Task context", kwargs["prompt"])
                        self.assertIn("full implementation diff", kwargs["prompt"])
                        implementer = kwargs["agents"]["implementer"]["prompt"]
                        self.assertIn("Implement the requested change directly", implementer)
                        self.assertIn("Do not create commits", implementer)
                        self.assertIn(str(plan.resolve()), kwargs["user_prompt"])
                        self.assertIn("Patch-log command", kwargs["user_prompt"])
                        if command[0] == "delegate":
                            self.assertIn("User request: --plan\n\nother.md", kwargs["user_prompt"])

    def test_plain_write_has_no_advisor_or_agents(self) -> None:
        args = argparse.Namespace(prompts=["go"], prompt_options=[], prompt_file=None, plan=None)
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict(os.environ, ADAPTER_ENV),
                patch("workflow.plan_workflow.read_stdin", return_value=None),
                patch("workflow.plan_workflow.command_log_path", return_value=Path(tmp) / "w.log"),
                patch("claude_runner.run_claude", return_value=0) as run_claude_mock,
            ):
                run_write(args)
        kwargs = run_claude_mock.call_args.kwargs
        self.assertIsNone(kwargs["advisor"])
        self.assertIsNone(kwargs["agents"])


class PermissionModeTests(unittest.TestCase):
    def test_permission_defaults_to_auto(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_PERMISSION_MODE": ""}):
            self.assertEqual(permission_mode(), "auto")

    def test_env_override_accepts_valid_modes(self) -> None:
        for mode in PERMISSION_MODES:
            with self.subTest(mode=mode), patch.dict(os.environ, {"CLAUDE_PERMISSION_MODE": mode}):
                self.assertEqual(permission_mode(), mode)

    def test_unknown_mode_fails_fast(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_PERMISSION_MODE": "yolo"}):
            with self.assertRaisesRegex(SystemExit, "Invalid permission mode"):
                permission_mode()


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
            patch("workflow.process_io.subprocess.Popen", side_effect=RuntimeError("stop")),
            patch("claude_runner.build_claude_argv", return_value=["claude"]) as build,
        ):
            with self.assertRaises(RuntimeError):
                run_claude(
                    prompt="SYSTEM",
                    model="sonnet",
                    effort="high",
                    permission_mode="acceptEdits",
                    user_prompt="USER",
                )
        self.assertEqual(build.call_args.kwargs["autocompact"], "750k")


class InteractiveStdinTests(unittest.TestCase):
    COMMON = "workflow.process_io"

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
    def test_error_result_reports_the_reason_and_preserves_the_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-claude"
            event = json.dumps({"type": "result", "is_error": True, "errors": ["Cannot start"]})
            script.write_text(
                f"#!/usr/bin/env python3.15\nprint({event!r})\nraise SystemExit(1)\n",
                encoding="utf-8",
            )
            script.chmod(0o755)
            log_path = Path(tmp) / "run.log"
            stdout, stderr = StringIO(), StringIO()
            with (
                patch.dict(os.environ, {"CLAUDE_BIN": str(script), "CLAUDE_COMMANDS_FORCE_STREAM": "1"}),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                code = run_claude(
                    prompt="SYSTEM",
                    model="sonnet",
                    effort="high",
                    permission_mode="auto",
                    user_prompt="USER",
                    log_path=log_path,
                )
            self.assertEqual(code, 1)
            self.assertIn("Claude failed: Cannot start", stderr.getvalue())
            self.assertIn("Claude failed: Cannot start", log_path.read_text(encoding="utf-8"))
            self.assertNotIn("Claude finished", stdout.getvalue())

    def test_large_stderr_is_drained_without_deadlock_and_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-claude"
            script.write_text(
                "#!/usr/bin/env python3.15\n"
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
                    user_prompt="USER",
                    log_path=log_path,
                )
            self.assertEqual(code, 0)
            self.assertIn("Claude finished", stdout.getvalue())
            self.assertGreater(len(stderr.getvalue()), 64 * 1024)
            self.assertIn("warning-warning-", log_path.read_text(encoding="utf-8"))


class EnvPinningTests(unittest.TestCase):
    def test_claude_environment_excludes_unrelated_gateway_variables(self) -> None:
        with patch.dict(os.environ, {
            "LITELLM_API_KEY": "placeholder",
            "PI_WRITE_MODEL": "placeholder",
            "ANTHROPIC_API_KEY": "placeholder",
        }):
            env = claude_environment()
        self.assertNotIn("LITELLM_API_KEY", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertEqual(env["ANTHROPIC_API_KEY"], "placeholder")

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

    def test_commands_home_uses_configured_value_or_default(self) -> None:
        with patch.dict(os.environ, {"CLAUDE_COMMANDS_HOME": " /x/home "}):
            self.assertEqual(commands_home(), Path("/x/home"))
        with patch.dict(os.environ, {"CLAUDE_COMMANDS_HOME": ""}):
            self.assertEqual(commands_home(), Path.home() / "Documents/ai-commands/claude-commands")


class SystemPromptTests(unittest.TestCase):
    def test_system_prompts_are_static_files(self) -> None:
        with patch.dict(os.environ, ADAPTER_ENV):
            plan = load_system_prompt("plan")
            write = load_system_prompt("write")
        self.assertNotIn("{{", plan)
        self.assertIn("impl-plan-html", plan)
        self.assertIn("forward", plan)
        self.assertNotIn("{{", write)
        self.assertIn("Invoke `/repo-convention-precedence`", write)
        self.assertIn("invoke `/create-tests`", write)
        self.assertIn("# Implementation", write)


    SKILL_REF = re.compile(r"`/([a-z][a-z0-9-]*)`")
    # Named deliberately as human-invoked-only, never as an instruction to invoke.
    ALLOWED_MENTIONS = {"wayfinder"}

    def test_system_prompts_reference_only_model_invocable_skills(self) -> None:
        root = Path.home() / ".claude" / "skills"
        if not root.is_dir():
            self.skipTest("no personal skills directory on this machine")
        with patch.dict(os.environ, ADAPTER_ENV):
            templates = {
                name: (system_prompts_dir() / f"{name}.md").read_text(encoding="utf-8")
                for name in ("plan", "write")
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
                    dead.append(f"{phase}.md -> /{skill}")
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
        args = parser().parse_args(["plan", "--ticket", "LOAN-901"])
        with (
            patch("workflow.plan_workflow.read_stdin", return_value=None),
            patch("workflow.plan_workflow.run_orca", side_effect=[ok, ok]) as run_orca,
        ):
            self.assertEqual(args.run(args), 0)

        self.assertEqual(run_orca.call_count, 2)
        create_args = run_orca.call_args_list[1].args[0]
        self.assertEqual(
            create_args[create_args.index("--worktree") + 1],
            f"path:{self.repo.resolve()}",
        )
        command = create_args[create_args.index("--command") + 1]
        self.assertEqual(
            shlex.split(command)[-5:],
            [sys.executable, str(CLAUDE_ADAPTER_HOME / "claude_runner.py"), "write", "--plan", str(self.plan.resolve())],
        )
        self.assertNotIn("send", create_args)

    def test_handoff_preserves_settings_when_the_new_shell_defines_its_own(self) -> None:
        (self.home / "system-prompts").symlink_to(SHARED_WORKFLOW_HOME / "system-prompts")
        stub = self.home / "fake Claude's CLI"
        stub.write_text(
            "#!/usr/bin/env python3.15\n"
            "import json, sys\n"
            "print(json.dumps({'type':'result', 'result':json.dumps(sys.argv[1:])}))\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)
        settings = {
            "CLAUDE_BIN": str(stub),
            "CLAUDE_COMMANDS_FORCE_STREAM": "1",
            "CLAUDE_DELEGATE_MODEL": "test-sonnet",
            "CLAUDE_DELEGATE_EFFORT": "high",
            "CLAUDE_DELEGATE_ADVISOR": "test-opus",
            "ANTHROPIC_API_KEY": "unrelated-placeholder",
            "LITELLM_API_KEY": "unrelated-placeholder",
        }
        args = parser().parse_args(["plan", "--ticket", "LOAN-901"])
        ok = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        with (
            patch.dict(os.environ, settings),
            patch("workflow.plan_workflow.read_stdin", return_value=None),
            patch("workflow.plan_workflow.run_orca", side_effect=[ok, ok]) as run_orca,
        ):
            self.assertEqual(args.run(args), 0)
        launch = run_orca.call_args.args[0]
        command = launch[launch.index("--command") + 1]
        self.assertNotIn("unrelated-placeholder", command)

        result = subprocess.run(
            ["zsh", "-f", "-c", command],
            cwd=self.repo,
            env={
                **os.environ,
                "CLAUDE_COMMANDS_HOME": "/wrong/runner",
                "AI_WORKFLOW_HOME": "/wrong/prompts",
                "CLAUDE_DELEGATE_ADVISOR": "wrong-advisor",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        claude_argv = json.loads(next(line for line in result.stdout.splitlines() if line.startswith("[")))
        self.assertEqual(claude_argv[claude_argv.index("--advisor") + 1], "test-opus")
        implementer = json.loads(claude_argv[claude_argv.index("--agents") + 1])["implementer"]
        self.assertEqual(implementer["model"], "test-sonnet")
        self.assertEqual(implementer["effort"], "high")

    def test_handoff_rejects_ticket_mismatched_metadata(self) -> None:
        rewrite_meta(self.plan, ticketId="LOAN-999")
        args = parser().parse_args(["plan", "--ticket", "LOAN-901"])
        with (
            patch("workflow.plan_workflow.read_stdin", return_value=None),
            self.assertRaisesRegex(SystemExit, "ticket mismatch"),
        ):
            args.run(args)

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
            with (
                patch.dict(os.environ, {**ADAPTER_ENV, "CLAUDE_COMMANDS_HOME": tmp}),
                patch("workflow.plan_workflow.read_stdin", return_value=None),
                patch("claude_runner.run_claude", return_value=0) as run_claude_mock,
            ):
                self.assertEqual(run_write(args), 0)
            kwargs = run_claude_mock.call_args.kwargs
            self.assertEqual(kwargs["log_path"].parent, Path(tmp) / "logs")
            self.assertTrue(kwargs["log_path"].name.startswith("claude-write-"))
            self.assertEqual(kwargs["model"], "claude-sonnet-5-5")
            self.assertEqual(kwargs["effort"], "medium")
            self.assertIsNone(kwargs["additional_dirs"])
            self.assertTrue(
                kwargs["user_prompt"].startswith(
                    "Implement the request according to the workflow instructions."
                )
            )


class ParserTests(unittest.TestCase):
    def test_missing_command_prints_usage(self) -> None:
        stderr = StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            parser().parse_args([])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("usage: claude-commands", stderr.getvalue())

    def test_review_is_absent_from_cli(self) -> None:
        root = parser()
        self.assertNotIn("review", root.format_help())
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            root.parse_args(["review"])
        self.assertEqual(error.exception.code, 2)

    def test_explicit_and_positional_prompts_are_preserved(self) -> None:
        args = parser().parse_args(["plan", "--ticket", "LOAN-1", "--prompt=-first", "second"])
        self.assertEqual(positional_prompts(args), ["-first", "second"])

    def test_help_shows_shell_command_names_and_plan_settings(self) -> None:
        for name, shell_name in (("plan", "claude-plan"), ("status", "claude-plan-status")):
            with self.subTest(command=name):
                stdout = StringIO()
                with redirect_stdout(stdout), self.assertRaises(SystemExit) as error:
                    parser().parse_args([name, "--help"])
                self.assertEqual(error.exception.code, 0)
                self.assertIn(f"usage: {shell_name}", stdout.getvalue())
                if name == "plan":
                    self.assertIn("CLAUDE_PLAN_MODEL", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
