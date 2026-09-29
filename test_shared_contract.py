#!/usr/bin/env python3
"""Cross-adapter contract: Claude Enterprise and Pi/LiteLLM share a plan store,
stylesheet, system-prompt templates, and runner plumbing — but never credentials
or writer selection."""

from __future__ import annotations

import ast
import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
HOMES = {
    "AI_WORKFLOW_HOME": str(ROOT / "workflow"),
    "CLAUDE_COMMANDS_HOME": str(ROOT / "claude-commands"),
    "PI_COMMANDS_HOME": str(ROOT / "pi-commands"),
}
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "claude-commands"))
sys.path.insert(0, str(ROOT / "pi-commands"))

from workflow import plan_store, runner_common  # noqa: E402
from workflow.plan_store import plan_dir_for, report_style_css, workflow_home  # noqa: E402
from workflow.prompt_render import load_system_prompt, render_context, system_prompts_dir  # noqa: E402
from workflow.testing import LITELLM_ENV  # noqa: E402

CLAUDE_RUNNER = ROOT / "claude-commands" / "claude_runner.py"
PI_RUNNER = ROOT / "pi-commands" / "pi_runner.py"
RUNNER_COMMON = ROOT / "workflow" / "runner_common.py"


def environment_reads(source_path: Path) -> set[str]:
    """Names read through os.environ / os.getenv in a module, by parsing its AST.

    Covers `os.environ.get(KEY, ...)`, `os.environ[KEY]`, and `os.getenv(KEY)`. A
    literal key contributes itself; an f-string key its literal prefix (`"PI_"` for
    `f"PI_{x}_MODEL"`). A key held in a local variable is resolved from that
    variable's assignments, and a key held in a function parameter from every
    call site's argument, so `_require_env("LITELLM_BASE_URL")` is seen as a read
    of LITELLM_BASE_URL. Anything still unresolved contributes "<dynamic>", which
    no prefix check accepts. Parsing rather than grepping keeps this independent
    of quote style or layout.
    """
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    enclosing: dict[ast.AST, ast.FunctionDef] = {}
    for function in functions.values():
        for node in ast.walk(function):
            enclosing[node] = function  # ast.walk is breadth-first: inner defs override

    def literal_prefixes(expr: ast.AST, scope: ast.FunctionDef | None, depth: int) -> set[str]:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return {expr.value}
        if isinstance(expr, ast.JoinedStr) and expr.values:
            first = expr.values[0]
            return {first.value} if isinstance(first, ast.Constant) else {"<dynamic>"}
        if isinstance(expr, ast.Name) and scope is not None and depth < 4:
            found: set[str] = set()
            for node in ast.walk(scope):
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == expr.id for target in node.targets
                ):
                    found |= literal_prefixes(node.value, scope, depth + 1)
            positional = [arg.arg for arg in scope.args.args]
            keyword_only = [arg.arg for arg in scope.args.kwonlyargs]
            if expr.id in positional or expr.id in keyword_only:
                for call in ast.walk(tree):
                    if not (
                        isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Name)
                        and call.func.id == scope.name
                    ):
                        continue
                    caller = enclosing.get(call)
                    if expr.id in positional and positional.index(expr.id) < len(call.args):
                        found |= literal_prefixes(
                            call.args[positional.index(expr.id)], caller, depth + 1
                        )
                    for keyword in call.keywords:
                        if keyword.arg == expr.id:
                            found |= literal_prefixes(keyword.value, caller, depth + 1)
            if found:
                return found
        return {"<dynamic>"}

    def is_environ(node: ast.AST) -> bool:
        return isinstance(node, ast.Attribute) and node.attr == "environ"

    names: set[str] = set()
    for node in ast.walk(tree):
        key: ast.AST | None = None
        if isinstance(node, ast.Subscript) and is_environ(node.value):
            key = node.slice
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            if node.func.attr == "get" and is_environ(node.func.value):
                key = node.args[0]
            elif node.func.attr == "getenv" and isinstance(node.func.value, ast.Name):
                key = node.args[0]
        if key is not None:
            names |= literal_prefixes(key, enclosing.get(node), 0)
    return names


def imported_modules(source_path: Path) -> set[str]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


class SharedContractTests(unittest.TestCase):
    def test_claude_and_pi_resolve_the_same_plan_dir(self) -> None:
        import claude_runner
        import pi_runner

        with tempfile.TemporaryDirectory() as tmp:
            env = {**HOMES, "AI_WORKFLOW_HOME": tmp}
            with patch.dict(os.environ, env):
                ticket = "LOAN-800"
                expected = Path(tmp) / "plans" / ticket
                self.assertEqual(plan_dir_for(ticket), expected)
                # Both runners drive the one shared plan flow, which owns write_meta.
                self.assertIs(claude_runner.plan_phase, runner_common.plan_phase)
                self.assertIs(pi_runner.plan_phase, runner_common.plan_phase)
                self.assertIs(runner_common.write_meta, plan_store.write_meta)

    def test_both_adapters_use_the_workflow_stylesheet(self) -> None:
        with patch.dict(os.environ, HOMES):
            css = workflow_home() / "report-style.css"
            self.assertTrue(css.is_file())
            self.assertEqual(report_style_css(), css)
            # plan_context_pairs is the only producer of the report stylesheet path for both.
            request = runner_common.PlanRequest(
                ticket="LOAN-800", prompts=[], paths=plan_store.plan_paths("LOAN-800")
            )
            pairs = dict(runner_common.plan_context_pairs(request, handoff_command="x"))
            self.assertEqual(pairs["Report stylesheet"], str(css))
        self.assertFalse(
            (ROOT / "pi-commands" / "report-style.css").exists(),
            "report styles must have one source of truth under workflow/",
        )
        self.assertFalse((ROOT / "claude-commands" / "report-style.css").exists())

    def test_write_prompts_share_one_static_file_context_carries_the_plan(self) -> None:
        import claude_runner
        import pi_runner

        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plans" / "LOAN-801" / "plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# approved\n", encoding="utf-8")
            with patch.dict(os.environ, HOMES):
                claude_context = runner_common.write_context(
                    str(plan), ["implement it"], patch_log_command=claude_runner.patch_log_command
                )
                pi_context = runner_common.write_context(
                    str(plan), ["implement it"], patch_log_command=pi_runner.patch_log_command
                )
                claude_prompt = load_system_prompt("write")
                pi_prompt = load_system_prompt("write")
                claude_context_block = render_context(runner_common.write_context_pairs(claude_context))
                pi_context_block = render_context(runner_common.write_context_pairs(pi_context))
        self.assertEqual(claude_context.ticket, "LOAN-801")
        self.assertEqual(pi_context.ticket, "LOAN-801")
        # Both adapters load the exact same static system prompt file.
        self.assertEqual(claude_prompt, pi_prompt)
        self.assertNotIn("{{", claude_prompt)
        self.assertIn("Invoke `/repo-convention-precedence`", claude_prompt)
        self.assertIn("invoke `/create-tests`", claude_prompt)
        # Only the generated context block differs, by patch-log command (each runner's own file).
        self.assertIn("claude_runner.py patch-log", claude_context_block)
        self.assertIn("pi_runner.py patch-log", pi_context_block)
        self.assertIn(str(plan.resolve()), claude_context_block)
        self.assertIn(str(plan.resolve()), pi_context_block)

    def test_review_prompts_share_one_static_file_context_carries_the_harness_sentence(self) -> None:
        import claude_runner
        import pi_runner

        with patch.dict(os.environ, HOMES):
            claude_prompt = load_system_prompt("review")
            pi_prompt = load_system_prompt("review")
            claude_context_block = render_context(
                runner_common.review_context_pairs(
                    ["review it"], "", review_evidence=claude_runner.REVIEW_EVIDENCE
                )
            )
            pi_context_block = render_context(
                runner_common.review_context_pairs(
                    ["review it"], "", review_evidence=pi_runner.REVIEW_EVIDENCE
                )
            )
        # Both adapters load the exact same static system prompt file.
        self.assertEqual(claude_prompt, pi_prompt)
        self.assertNotIn("{{", claude_prompt)
        # Only the generated context block differs, by harness-specific evidence sentence.
        self.assertIn("gh stack view", claude_context_block)
        self.assertNotIn("gh stack view", pi_context_block)

    def test_no_adapter_specific_prompt_trees_remain(self) -> None:
        self.assertFalse((ROOT / "claude-commands" / "prompts").exists())
        self.assertFalse((ROOT / "pi-commands" / "prompts").exists())
        self.assertFalse((ROOT / "workflow" / "house-rules").exists())
        with patch.dict(os.environ, HOMES):
            for role in ("plan", "write", "review"):
                self.assertTrue((system_prompts_dir() / f"{role}.md").is_file())

    def test_help_is_owned_by_the_runners_not_the_shell_wrappers(self) -> None:
        # The zsh wrappers must not carry a second copy of the usage text.
        for wrapper in (
            ROOT / "pi-commands" / "pi-commands.zsh",
            ROOT / "claude-commands" / "claude-commands.zsh",
        ):
            with self.subTest(wrapper=wrapper.name):
                text = wrapper.read_text(encoding="utf-8")
                self.assertNotIn("Usage:", text)
                self.assertNotIn("<<'EOF'", text)


class CredentialIsolationTests(unittest.TestCase):
    """The two harnesses must never be able to leak the other's credentials."""

    def test_pi_env_never_carries_claude_variables(self) -> None:
        import pi_runner

        with patch.dict(
            os.environ,
            {
                **HOMES,
                **LITELLM_ENV,
                "CLAUDE_WRITE_MODEL": "sonnet",
                "ANTHROPIC_API_KEY": "sk-ant-personal",
            },
        ):
            env = pi_runner.pi_environment()
        self.assertNotIn("CLAUDE_WRITE_MODEL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        # The key is resolved by models.json's "!print-litellm-key.sh" command, not
        # from the Pi child's own environment, so bash-tool calls no longer
        # passively inherit it (a deliberate read of litellm.env is still
        # possible — Pi's bash tool is unsandboxed, not sandboxed).
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertEqual(env["LITELLM_BASE_URL"], LITELLM_ENV["LITELLM_BASE_URL"])

    def test_claude_env_never_carries_litellm_or_pi_variables(self) -> None:
        import claude_runner

        with patch.dict(
            os.environ,
            {
                **HOMES,
                **LITELLM_ENV,
                "CLAUDE_WRITE_MODEL": "sonnet",
            },
        ):
            env = claude_runner.claude_environment()
        self.assertNotIn("LITELLM_VIRTUAL_KEY", env)
        self.assertNotIn("LITELLM_BASE_URL", env)
        self.assertNotIn("PI_WRITE_MODEL", env)
        self.assertNotIn("PI_PLAN_THINKING", env)
        self.assertEqual(env["CLAUDE_WRITE_MODEL"], "sonnet")

    def test_runners_never_import_each_other(self) -> None:
        self.assertNotIn("pi_runner", imported_modules(CLAUDE_RUNNER))
        self.assertNotIn("claude_runner", imported_modules(PI_RUNNER))

    def test_each_runner_reads_only_its_own_variable_prefixes(self) -> None:
        claude_reads = environment_reads(CLAUDE_RUNNER)
        self.assertTrue(claude_reads, "sanity: claude_runner reads some configuration")
        for name in claude_reads:
            with self.subTest(runner="claude", variable=name):
                self.assertTrue(name.startswith("CLAUDE_"), f"claude_runner reads {name!r}")

        pi_reads = environment_reads(PI_RUNNER)
        self.assertTrue(pi_reads, "sanity: pi_runner reads some configuration")
        for name in pi_reads:
            with self.subTest(runner="pi", variable=name):
                self.assertTrue(
                    name.startswith(("PI_", "LITELLM_")), f"pi_runner reads {name!r}"
                )

    def test_shared_plumbing_reads_no_harness_credentials(self) -> None:
        for name in environment_reads(RUNNER_COMMON):
            with self.subTest(variable=name):
                self.assertFalse(
                    name.startswith(("CLAUDE_", "LITELLM_", "PI_")) or name == "<dynamic>",
                    f"runner_common reads {name!r}",
                )

    def test_handoff_writer_is_fixed_per_adapter_not_selectable(self) -> None:
        import claude_runner
        import pi_runner

        for module, writer in ((pi_runner, "pi-write"), (claude_runner, "claude-write")):
            with self.subTest(adapter=module.__name__):
                # run_handoff_for takes the ticket and nothing else...
                params = inspect.signature(module.run_handoff_for).parameters
                self.assertEqual(list(params), ["ticket"])
                # ...and always asks the shared spawner for its own writer.
                with (
                    patch.dict(os.environ, {**HOMES, **LITELLM_ENV}),
                    patch(f"{module.__name__}.spawn_handoff", return_value=0) as spawn,
                ):
                    self.assertEqual(module.run_handoff_for("LOAN-802"), 0)
                spawn.assert_called_once_with("LOAN-802", write_command=writer)
                # No subcommand accepts a runner selector.
                for argv in (["handoff", "LOAN-802"], ["write", "x"], ["plan", "--ticket", "LOAN-802"]):
                    self.assertFalse(hasattr(module.parser().parse_args(argv), "runner"))


class PlanRenderContractTests(unittest.TestCase):
    """Both adapters must hand-author plan.html via impl-plan-html and keep it in forward sync."""

    def _context_block(self, handoff_command: str) -> str:
        request = runner_common.PlanRequest(
            ticket="LOAN-900", prompts=["plan it"], paths=plan_store.plan_paths("LOAN-900")
        )
        pairs = runner_common.plan_context_pairs(request, handoff_command=handoff_command)
        return render_context(pairs)

    def test_plan_system_prompt_is_static_and_context_carries_the_handoff_command(self) -> None:
        with patch.dict(os.environ, HOMES):
            prompt = load_system_prompt("plan")
            contexts = {
                "claude": self._context_block("claude-handoff LOAN-900"),
                "pi": self._context_block("pi-handoff LOAN-900"),
            }
        self.assertNotIn("{{", prompt, "unresolved variable in the plan system prompt")
        for name, text in contexts.items():
            with self.subTest(adapter=name):
                self.assertIn(f"{name}-handoff LOAN-900", text)

    def test_plan_template_references_impl_plan_html(self) -> None:
        with patch.dict(os.environ, HOMES):
            prompt = load_system_prompt("plan")
        self.assertIn("impl-plan-html", prompt)
        self.assertIn("forward", prompt)


if __name__ == "__main__":
    unittest.main()
