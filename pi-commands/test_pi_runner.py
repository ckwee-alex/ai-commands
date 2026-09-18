#!/usr/bin/env python3
"""Behavioral tests for the Pi/LiteLLM adapter."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from pi_runner import (
    PROVIDER,
    REVIEW_EVIDENCE,
    REVIEW_TOOLS,
    PhaseConfig,
    build_pi_argv,
    litellm_base_url,
    litellm_phase_config,
    litellm_virtual_key,
    parser,
    phase_model,
    phase_thinking,
    pi_environment,
    render_stream_event,
    run_handoff_for,
    run_pi,
    run_plan,
    run_review,
    run_write,
)
from workflow.plan_store import plan_paths
from workflow.prompt_render import render_system_prompt
from workflow.runner_common import patch_log
from workflow.testing import LITELLM_ENV, approved_plan, env_without, rewrite_meta

SHARED_WORKFLOW_HOME = Path(__file__).resolve().parent.parent / "workflow"
PI_ADAPTER_HOME = Path(__file__).resolve().parent
ADAPTER_ENV = {
    "AI_WORKFLOW_HOME": str(SHARED_WORKFLOW_HOME),
    "PI_COMMANDS_HOME": str(PI_ADAPTER_HOME),
    **LITELLM_ENV,
}


class ArgvConstructionTests(unittest.TestCase):
    def argv(self, **overrides: object) -> list[str]:
        kwargs: dict[str, object] = {
            "binary": "pi",
            "model": "litellm-claude-sonnet",
            "thinking": "high",
            "system_prompt": "SYSTEM",
            "user_prompt": "USER",
        }
        kwargs.update(overrides)
        return build_pi_argv(**kwargs)  # type: ignore[arg-type]

    def test_core_flags_present(self) -> None:
        argv = self.argv()
        self.assertEqual(argv[0], "pi")
        self.assertEqual(argv[argv.index("--provider") + 1], "litellm")
        self.assertEqual(argv[argv.index("--model") + 1], "litellm-claude-sonnet")
        self.assertEqual(argv[argv.index("--thinking") + 1], "high")
        self.assertEqual(argv[argv.index("--append-system-prompt") + 1], "SYSTEM")

    def test_virtual_key_never_appears_on_argv(self) -> None:
        # The key would be visible in `ps`; Pi resolves it by running
        # models.json's "!print-litellm-key.sh" command instead.
        with patch.dict(os.environ, LITELLM_ENV):
            argv = self.argv()
        self.assertNotIn("--api-key", argv)
        self.assertNotIn("sk-litellm-test-key", argv)

    def test_prompt_is_last_argument(self) -> None:
        for stream in (False, True):
            with self.subTest(stream=stream):
                argv = self.argv(stream=stream)
                self.assertEqual(argv[-1], "USER")
                self.assertEqual(argv[-3], "--append-system-prompt")

    def test_stream_mode_adds_print_and_json_mode(self) -> None:
        argv = self.argv(stream=True)
        self.assertIn("--print", argv)
        self.assertEqual(argv[argv.index("--mode") + 1], "json")

    def test_interactive_mode_omits_print_and_mode_flags(self) -> None:
        argv = self.argv(stream=False)
        self.assertNotIn("--print", argv)
        self.assertNotIn("--mode", argv)

    def test_provider_is_pinned_even_if_env_asks_otherwise(self) -> None:
        self.assertEqual(PROVIDER, "litellm")
        with patch.dict(os.environ, {"PI_PROVIDER": "openai"}):
            argv = self.argv()
        self.assertEqual(argv[argv.index("--provider") + 1], "litellm")

    def test_review_uses_read_only_allowlist(self) -> None:
        argv = self.argv(tools=REVIEW_TOOLS)
        self.assertEqual(argv[argv.index("--tools") + 1], "read,grep,find,ls")
        self.assertNotIn("bash", REVIEW_TOOLS.split(","))
        self.assertNotIn("--exclude-tools", argv)

    def test_review_disables_extensions_and_project_trust(self) -> None:
        # --tools only allowlists model-callable tools; extensions run arbitrary
        # code with full permissions regardless of --tools, and a trusted project
        # can auto-load project-local extensions/config. Both must be off for the
        # read-only guarantee to hold.
        argv = self.argv(tools=REVIEW_TOOLS)
        self.assertIn("--no-extensions", argv)
        self.assertIn("--no-approve", argv)

    def test_no_tools_flag_when_not_restricted(self) -> None:
        argv = self.argv()
        self.assertNotIn("--tools", argv)
        self.assertNotIn("--no-extensions", argv)
        self.assertNotIn("--no-approve", argv)

    def test_skills_are_not_wired_on_argv(self) -> None:
        # Skill discovery lives in ~/.pi/agent/settings.json only. No environment
        # variable can add a skill path to argv.
        with patch.dict(os.environ, {"PI_SKILLS_DIR": "/some/dir"}):
            argv = self.argv()
        self.assertNotIn("--skill", argv)


class LiteLLMConfigTests(unittest.TestCase):
    def test_missing_base_url_fails_with_actionable_message(self) -> None:
        with patch.dict(os.environ, env_without("LITELLM_BASE_URL"), clear=True):
            with self.assertRaisesRegex(SystemExit, "LITELLM_BASE_URL"):
                litellm_base_url()

    def test_missing_virtual_key_fails(self) -> None:
        with patch.dict(os.environ, env_without("LITELLM_VIRTUAL_KEY"), clear=True):
            with self.assertRaisesRegex(SystemExit, "LITELLM_VIRTUAL_KEY"):
                litellm_virtual_key()

    def test_missing_phase_model_fails(self) -> None:
        with patch.dict(os.environ, env_without("PI_PLAN_MODEL"), clear=True):
            with self.assertRaisesRegex(SystemExit, "PI_PLAN_MODEL"):
                phase_model("plan")

    def test_phase_model_present_resolves(self) -> None:
        with patch.dict(os.environ, LITELLM_ENV):
            self.assertEqual(phase_model("write"), "litellm-claude-sonnet")
            self.assertEqual(phase_model("review"), "litellm-gpt-5")

    def test_phase_thinking_defaults_match_readme(self) -> None:
        names = ("PI_PLAN_THINKING", "PI_WRITE_THINKING", "PI_REVIEW_THINKING")
        with patch.dict(os.environ, env_without(*names), clear=True):
            self.assertEqual(phase_thinking("plan"), "high")
            self.assertEqual(phase_thinking("write"), "medium")
            self.assertEqual(phase_thinking("review"), "high")

    def test_phase_thinking_rejects_invalid_level(self) -> None:
        with patch.dict(os.environ, {"PI_WRITE_THINKING": "extreme"}):
            with self.assertRaisesRegex(SystemExit, "Invalid PI_WRITE_THINKING"):
                phase_thinking("write")

    def test_phase_config_checks_every_setting_and_returns_the_route(self) -> None:
        with patch.dict(os.environ, LITELLM_ENV):
            self.assertEqual(
                litellm_phase_config("review"),
                PhaseConfig(model="litellm-gpt-5", thinking="high"),
            )
        for missing in ("LITELLM_BASE_URL", "LITELLM_VIRTUAL_KEY", "PI_REVIEW_MODEL"):
            with self.subTest(missing=missing):
                env = {**env_without(*LITELLM_ENV), **LITELLM_ENV}
                env.pop(missing)
                with patch.dict(os.environ, env, clear=True):
                    with self.assertRaisesRegex(SystemExit, missing):
                        litellm_phase_config("review")


class FailEarlyTests(unittest.TestCase):
    """Missing gateway config must exit before any plan-store side effect."""

    def _env(self, tmp: str) -> dict[str, str]:
        return {
            **env_without(*LITELLM_ENV),
            "AI_WORKFLOW_HOME": tmp,
            "PI_COMMANDS_HOME": str(PI_ADAPTER_HOME),
        }

    def test_plan_with_missing_config_writes_no_meta_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(
                ticket="LOAN-960",
                prompts=["plan it"],
                prompt_options=[],
                prompt_file=None,
                no_handoff=True,
                replan=False,
            )
            with (
                patch.dict(os.environ, self._env(tmp), clear=True),
                patch("workflow.runner_common.read_stdin", return_value=None),
                patch("pi_runner.run_pi", side_effect=AssertionError("must not run")),
            ):
                with self.assertRaisesRegex(SystemExit, "LITELLM_BASE_URL"):
                    run_plan(args)
            self.assertFalse(plan_paths("LOAN-960").meta.exists())

    def test_replan_with_missing_config_keeps_the_approval_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, self._env(tmp), clear=True):
                approved = plan_paths("LOAN-961").approved
                approved.parent.mkdir(parents=True)
                approved.touch()
                args = argparse.Namespace(
                    ticket="LOAN-961",
                    prompts=[],
                    prompt_options=[],
                    prompt_file=None,
                    no_handoff=True,
                    replan=True,
                )
                with (
                    patch("workflow.runner_common.read_stdin", return_value=None),
                    patch("pi_runner.run_pi", side_effect=AssertionError("must not run")),
                ):
                    with self.assertRaises(SystemExit):
                        run_plan(args)
                self.assertTrue(approved.exists())

    def test_plan_with_approved_marker_and_missing_config_does_not_hand_off(self) -> None:
        # The approved-plan shortcut hands off to pi-write, which needs the gateway
        # too, so the config check must run before that branch is reached.
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, self._env(tmp), clear=True):
                approved = plan_paths("LOAN-962").approved
                approved.parent.mkdir(parents=True)
                approved.touch()
                args = argparse.Namespace(
                    ticket="LOAN-962",
                    prompts=[],
                    prompt_options=[],
                    prompt_file=None,
                    no_handoff=False,
                    replan=False,
                )
                with (
                    patch("workflow.runner_common.read_stdin", return_value=None),
                    patch(
                        "pi_runner.run_handoff_for",
                        side_effect=AssertionError("handoff must not start"),
                    ),
                ):
                    with self.assertRaisesRegex(SystemExit, "LITELLM_BASE_URL"):
                        run_plan(args)

    def test_write_and_review_fail_before_reading_prompts(self) -> None:
        for command in (run_write, run_review):
            with self.subTest(command=command.__name__):
                args = argparse.Namespace(
                    prompts=["x"], prompt_options=[], prompt_file=None, plan=None
                )
                with (
                    patch.dict(os.environ, env_without(*LITELLM_ENV), clear=True),
                    patch(
                        "workflow.runner_common.read_user_prompts",
                        side_effect=AssertionError("prompts read before config check"),
                    ),
                ):
                    with self.assertRaisesRegex(SystemExit, "LITELLM_BASE_URL"):
                        command(args)


class EnvIsolationTests(unittest.TestCase):
    def test_claude_variables_never_reach_pi_subprocess(self) -> None:
        with patch.dict(
            os.environ,
            {"CLAUDE_WRITE_MODEL": "sonnet", "CLAUDE_PERMISSION_MODE": "acceptEdits"},
            clear=False,
        ):
            env = pi_environment()
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("CLAUDE_PERMISSION_MODE", env)

    def test_direct_anthropic_credentials_never_reach_pi_subprocess(self) -> None:
        # Pi talks to Anthropic only via the gateway; a personal key or base URL
        # exported in the shell is Enterprise-side state and must not cross over.
        with patch.dict(
            os.environ,
            {
                "ANTHROPIC_API_KEY": "sk-ant-personal",
                "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
                "ANTHROPIC_AUTH_TOKEN": "token",
            },
            clear=False,
        ):
            env = pi_environment()
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)

    def test_litellm_base_url_is_preserved_but_virtual_key_is_stripped(self) -> None:
        # LITELLM_BASE_URL is harmless in the child's env. LITELLM_VIRTUAL_KEY must
        # not be: plan/write sessions are unsandboxed, so anything Pi's `bash` tool
        # spawns would otherwise inherit the gateway key too. models.json's apiKey
        # resolves the key itself via print-litellm-key.sh, which reads
        # litellm.env directly, so the child never needs this variable.
        with patch.dict(os.environ, LITELLM_ENV, clear=False):
            env = pi_environment()
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertEqual(env["LITELLM_BASE_URL"], "https://litellm.internal.example.com")


class ModelRoutingTests(unittest.TestCase):
    def test_each_phase_routes_to_its_own_model_and_thinking(self) -> None:
        for phase, expected_model, expected_thinking in (
            ("plan", "litellm-claude-sonnet", "high"),
            ("write", "litellm-claude-sonnet", "medium"),
            ("review", "litellm-gpt-5", "high"),
        ):
            with self.subTest(phase=phase):
                with (
                    patch.dict(os.environ, LITELLM_ENV, clear=False),
                    patch("pi_runner.use_stream_mode", return_value=True),
                    patch(
                        "workflow.runner_common.subprocess.Popen",
                        side_effect=RuntimeError("stop"),
                    ),
                    patch("pi_runner.build_pi_argv", return_value=["pi"]) as build,
                ):
                    with self.assertRaises(RuntimeError):
                        run_pi(prompt="SYSTEM", config=litellm_phase_config(phase))
                self.assertEqual(build.call_args.kwargs["model"], expected_model)
                self.assertEqual(build.call_args.kwargs["thinking"], expected_thinking)
                self.assertNotIn("api_key", build.call_args.kwargs)


class JsonEventRenderTests(unittest.TestCase):
    """Event shapes follow pi's docs/json.md (AgentSessionEvent)."""

    def test_session_header_announces_cwd(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            render_stream_event(
                {"type": "session", "version": 3, "id": "x", "cwd": "/repo"}, {}, None
            )
        self.assertIn("/repo", stdout.getvalue())

    def test_text_delta_streams_without_extra_newlines(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            render_stream_event(
                {
                    "type": "message_update",
                    "message": {},
                    "assistantMessageEvent": {"type": "text_delta", "delta": "Hello"},
                },
                {},
                None,
            )
        self.assertEqual(stdout.getvalue(), "Hello")

    def test_tool_execution_start_is_announced(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            render_stream_event(
                {"type": "tool_execution_start", "toolCallId": "1", "toolName": "read", "args": {}},
                {},
                None,
            )
        self.assertIn("read", stdout.getvalue())

    def test_tool_execution_error_is_surfaced(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            render_stream_event(
                {
                    "type": "tool_execution_end",
                    "toolCallId": "1",
                    "toolName": "read",
                    "result": {},
                    "isError": True,
                },
                {},
                None,
            )
        self.assertIn("Tool error: read", stdout.getvalue())

    def test_agent_end_reports_finished(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            render_stream_event({"type": "agent_end", "messages": []}, {}, None)
        self.assertIn("Pi finished", stdout.getvalue())


class PromptRenderTests(unittest.TestCase):
    def test_write_prompt_shares_template_with_claude_and_accepts_pi_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-950" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# approved\n", encoding="utf-8")
            with patch.dict(os.environ, {"AI_WORKFLOW_HOME": str(SHARED_WORKFLOW_HOME)}):
                prompt = render_system_prompt(
                    "write",
                    {
                        "userRequest": "implement it",
                        "planPath": str(plan.resolve()),
                        "planDir": str(plan.parent),
                        "implementationLogPath": str(plan.parent / "implementation-log.json"),
                        "metaPath": str(plan.parent / "meta.json"),
                        "patchLogCommand": "python3 pi_runner.py patch-log --plan x --json y",
                    },
                )
        self.assertIn("Invoke `/repo-convention-precedence`", prompt)
        self.assertIn(str(plan.resolve()), prompt)

    def test_review_prompt_tells_pi_it_has_no_shell(self) -> None:
        with patch.dict(os.environ, {"AI_WORKFLOW_HOME": str(SHARED_WORKFLOW_HOME)}):
            prompt = render_system_prompt(
                "review",
                {"userRequest": "review it", "planPath": "", "reviewEvidence": REVIEW_EVIDENCE},
            )
        self.assertIn("no shell", prompt)
        self.assertNotIn("gh stack view", prompt)
        self.assertNotIn("{{", prompt)

    def test_review_tool_restriction_documented_in_pi_readme(self) -> None:
        readme = (PI_ADAPTER_HOME / "README.md").read_text(encoding="utf-8")
        self.assertIn("unsandboxed", readme)
        self.assertIn("--tools read,grep,find,ls", readme)


class ToolRestrictionCallSiteTests(unittest.TestCase):
    def test_run_review_passes_read_only_allowlist_through(self) -> None:
        args = argparse.Namespace(prompts=["review it"], prompt_options=[], prompt_file=None, plan=None)
        with (
            patch.dict(os.environ, ADAPTER_ENV),
            patch("workflow.runner_common.read_stdin", return_value=None),
            patch("pi_runner.run_pi", return_value=0) as run_pi_mock,
        ):
            self.assertEqual(run_review(args), 0)
        self.assertEqual(run_pi_mock.call_args.kwargs["tools"], REVIEW_TOOLS)
        self.assertIn("no shell", run_pi_mock.call_args.kwargs["prompt"])

    def test_plan_and_write_are_not_tool_restricted(self) -> None:
        args = argparse.Namespace(prompts=["implement it"], prompt_options=[], prompt_file=None, plan=None)
        with (
            patch.dict(os.environ, ADAPTER_ENV),
            patch("workflow.runner_common.read_stdin", return_value=None),
            patch("pi_runner.run_pi", return_value=0) as run_pi_mock,
        ):
            self.assertEqual(run_write(args), 0)
        self.assertIsNone(run_pi_mock.call_args.kwargs["tools"])


class HandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "commands home"
        self.repo = self.home / "repo with spaces"
        self.repo.mkdir(parents=True)
        self.plan = approved_plan(self.home, "LOAN-951", repo=self.repo)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _env(self) -> dict[str, str]:
        return {
            **LITELLM_ENV,
            "PI_COMMANDS_HOME": str(self.home),
            "AI_WORKFLOW_HOME": str(self.home),
        }

    def test_handoff_always_starts_pi_write_never_claude_write(self) -> None:
        ok = subprocess.CompletedProcess([], 0, stdout='{"ok":true}', stderr="")
        with (
            patch.dict(os.environ, self._env()),
            patch("workflow.runner_common.run_orca", side_effect=[ok, ok]) as run_orca,
        ):
            self.assertEqual(run_handoff_for("LOAN-951"), 0)
        create_args = run_orca.call_args_list[1].args[0]
        command = create_args[create_args.index("--command") + 1]
        self.assertEqual(shlex.split(command), ["pi-write", "--plan", str(self.plan.resolve())])
        self.assertEqual(
            create_args[create_args.index("--worktree") + 1],
            f"path:{self.repo.resolve()}",
        )

    def test_handoff_rejects_ticket_mismatched_metadata(self) -> None:
        rewrite_meta(self.plan, ticketId="LOAN-999")
        with patch.dict(os.environ, self._env()):
            with self.assertRaisesRegex(SystemExit, "ticket mismatch"):
                run_handoff_for("LOAN-951")

    def test_handoff_with_missing_write_config_never_reaches_orca(self) -> None:
        # The spawned terminal runs pi-write, so PI_WRITE_MODEL is what it needs;
        # the failure is reported here, by name, before Orca is contacted.
        env = {
            **env_without(*LITELLM_ENV),
            "PI_COMMANDS_HOME": str(self.home),
            "AI_WORKFLOW_HOME": str(self.home),
            **{k: v for k, v in LITELLM_ENV.items() if k != "PI_WRITE_MODEL"},
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch(
                "workflow.runner_common.run_orca",
                side_effect=AssertionError("orca must not be contacted"),
            ),
        ):
            with self.assertRaisesRegex(SystemExit, "PI_WRITE_MODEL"):
                run_handoff_for("LOAN-951")


class ImplementationLogTests(unittest.TestCase):
    def test_patch_log_subcommand_is_wired_to_the_shared_implementation(self) -> None:
        args = parser().parse_args(["patch-log", "--plan", "x", "--json", "{}"])
        self.assertIs(args.run, patch_log)


class StatusTests(unittest.TestCase):
    def test_status_lists_only_pi_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            plan_dir = home / "plans" / "LOAN-953"
            plan_dir.mkdir(parents=True)
            (plan_dir / "pi-write-20260101-000000-000000.log").touch()
            (plan_dir / "claude-write-20260101-000000-000000.log").touch()
            stdout = StringIO()
            with (
                patch.dict(
                    os.environ,
                    {"PI_COMMANDS_HOME": str(home), "AI_WORKFLOW_HOME": str(home)},
                ),
                redirect_stdout(stdout),
            ):
                args = parser().parse_args(["status", "LOAN-953", "--json"])
                self.assertEqual(args.run(args), 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(len(payload["logs"]), 1)
            self.assertTrue(payload["logs"][0].endswith("pi-write-20260101-000000-000000.log"))


class ParserTests(unittest.TestCase):
    def test_write_has_no_runner_flag(self) -> None:
        args = parser().parse_args(["write", "implement it"])
        self.assertFalse(hasattr(args, "runner"))

    def test_handoff_has_no_runner_flag(self) -> None:
        args = parser().parse_args(["handoff", "LOAN-1"])
        self.assertFalse(hasattr(args, "runner"))

    def test_help_exits_zero_without_any_gateway_config(self) -> None:
        with patch.dict(os.environ, env_without(*LITELLM_ENV), clear=True):
            with self.assertRaises(SystemExit) as ctx:
                parser().parse_args(["plan", "--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_help_names_the_shell_command_and_pi_settings(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout), self.assertRaises(SystemExit):
            parser().parse_args(["plan", "--help"])
        text = stdout.getvalue()
        self.assertIn("usage: pi-plan", text)
        self.assertIn("--no-handoff", text)
        self.assertIn("PI_PLAN_MODEL", text)


@unittest.skipIf(shutil.which("zsh") is None, "zsh not available")
class WrapperTests(unittest.TestCase):
    """pi-commands.zsh must scope litellm.env and PI_* to the pi child."""

    WRAPPER = PI_ADAPTER_HOME / "pi-commands.zsh"

    def _zsh(self, script: str, home: Path | None) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LITELLM_", "PI_"))}
        if home is not None:
            env["PI_COMMANDS_HOME"] = str(home)
        return subprocess.run(
            ["zsh", "-f", "-c", script],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_sourcing_the_wrapper_does_not_export_the_key_into_the_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "litellm.env").write_text("LITELLM_VIRTUAL_KEY=leak-test\n", encoding="utf-8")
            result = self._zsh(
                f'source "{self.WRAPPER}"; print -r -- "${{LITELLM_VIRTUAL_KEY-unset}}"', home
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "unset")

    def test_sourcing_the_wrapper_defines_no_pi_variable_in_the_shell(self) -> None:
        # README §Isolation: the interactive shell never holds LITELLM_*/PI_*.
        result = self._zsh(
            f'source "{self.WRAPPER}"; print -r -- ${{(k)parameters[(I)PI_*]}}', None
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def test_dispatch_hands_the_key_and_home_to_the_pi_child_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "litellm.env").write_text("LITELLM_VIRTUAL_KEY=child-only\n", encoding="utf-8")
            (home / "pi_runner.py").write_text(
                textwrap.dedent(
                    """\
                    import os, sys
                    print(sys.argv[1], os.environ.get("LITELLM_VIRTUAL_KEY", "unset"),
                          os.environ.get("PI_COMMANDS_HOME", "unset"))
                    """
                ),
                encoding="utf-8",
            )
            result = self._zsh(
                f'source "{self.WRAPPER}"; PI_COMMANDS_QUIET=1 pi-write x; '
                'print -r -- "after:${LITELLM_VIRTUAL_KEY-unset}"',
                home,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(), [f"write child-only {home}", "after:unset"]
        )

    def test_help_after_double_dash_is_passed_through_as_prompt_text(self) -> None:
        # `--` is the standard end-of-options marker; argparse itself treats a
        # literal --help after it as positional text (see build_parser tests).
        # The wrapper's own pre-scan for the help fast path must honor the same
        # marker instead of pre-empting argparse's semantics.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "litellm.env").write_text("LITELLM_VIRTUAL_KEY=child-only\n", encoding="utf-8")
            (home / "pi_runner.py").write_text(
                "import sys\nprint(*sys.argv[1:])\n", encoding="utf-8"
            )
            result = self._zsh(
                f'source "{self.WRAPPER}"; PI_COMMANDS_QUIET=1 '
                'pi-plan --ticket LOAN-1 -- --help',
                home,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "plan --ticket LOAN-1 -- --help")

    def test_help_is_answered_by_the_runner_without_loading_the_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # A litellm.env whose sourcing would abort proves --help never reads it.
            # The runner is symlinked so its repo-root lookup still resolves.
            home = Path(tmp)
            os.symlink(PI_ADAPTER_HOME / "pi_runner.py", home / "pi_runner.py")
            (home / "litellm.env").write_text("exit 99\n", encoding="utf-8")
            result = self._zsh(
                f'source "{self.WRAPPER}"; PI_COMMANDS_QUIET=1 pi-plan --help', home
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: pi-plan", result.stdout)
        self.assertIn("--no-handoff", result.stdout)


if __name__ == "__main__":
    unittest.main()
