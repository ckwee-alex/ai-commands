# Workflow

Shared plan contract for `claude-commands` and `pi-commands`. Isolation and pinned handoff live in the [root README](../README.md).

## System prompts

One **static file** per role: `system-prompts/{plan,write,review}.md`. Both runners load it verbatim (`prompt_render.load_system_prompt`) as `--append-system-prompt` — no `{{variable}}` placeholders, no substitution, so you can edit these three files freely at any time without touching Python.

Everything that varies per run (the ticket, plan-store paths, the user's request, which `patch-log`/handoff command to run, and a harness-specific evidence sentence for review — Claude is told to inspect `gh stack view` and the diff; Pi, which reviews with `--tools read,grep,find,ls` and no shell, is told to review the working tree directly) is instead assembled as an ordered list of `(label, value)` pairs in `runner_common.py` (`plan_context_pairs`, `write_context_pairs`, `review_context_pairs`) and formatted by `prompt_render.render_context()` into a "Task context" block appended to the phase's user-turn message. Empty values (e.g. no plan given) are omitted from the block. Plan-store paths come from `plan_store.py`.

## Plan artifacts

| File | Audience | Rule |
|------|----------|------|
| `plan.md` | Agent | Full spec: every command, every caveat |
| `plan.html` | Human | Scan-first overview via `/impl-plan-html`; **forward edit** the sections the `plan.md` diff implies |
| `.approved`, `meta.json`, `implementation-log.json` | Lifecycle | Shared under `plans/<TICKET>/` |

Read the plan in `plan.md`; scan it in `plan.html`. Agent-only verification, release tracking, and review logs stay in markdown. Presentation tokens: `report-style.css` (inlined) and [anthropics/html-effectiveness](https://github.com/anthropics/html-effectiveness) `16-implementation-plan` / contents-rail patterns.

`runner_common.py` is the harness-neutral half of both runners: prompt collection, plan lookup, the three phase flows (`plan_phase`, `write_phase`, `review_phase` — each loads the static system prompt, builds the task-context block, and hands the runner one `PhaseInvocation`), the stream loop, Orca handoff (`spawn_handoff`, writer pinned by the caller), status, `patch-log`, and the shared argv parser including every `--help` text. It reads no `CLAUDE_*`/`LITELLM_*`/`PI_*` variable: a runner describes itself with an `Adapter` (name, log root, patch-log command, review sentence) and passes in the values it read (`debug_argv(..., enabled=)`, `stream_mode(forced)`). Plan artifacts are addressed through `plan_store.PlanPaths`, never string-keyed dicts. Other files here (`plan_store.py`, `markdown_render.py`, `render_digest.py`, `automation-prompts/`, `testing.py` for shared test fixtures) do what their names say.

## Consume

Same approved plan, either adapter:

```zsh
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
pi-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
```

Move the store with `AI_WORKFLOW_HOME`.
