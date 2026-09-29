# Workflow

Shared plan contract for `claude-commands` and `pi-commands`. Isolation and pinned handoff live in the [root README](../README.md).

## Templates

One **template** per role: `system-prompts/{plan,write,review}.md.tpl`. Both runners render it as `--append-system-prompt`. Edit those three files. A leftover `{{variable}}` fails in `prompt_render.py`.

Harness-only substitutions, each supplied by both runners: `patchLogCommand` (which runner's `patch-log` to call), `handoffCommand` (`claude-handoff` or `pi-handoff`), and `reviewEvidence` (one sentence in `review.md.tpl` — Claude is told to inspect `gh stack view` and the diff; Pi, which reviews with `--tools read,grep,find,ls` and no shell, is told to review the working tree directly). Plan-store paths come from `plan_store.py`.

## Plan artifacts

| File | Audience | Rule |
|------|----------|------|
| `plan.md` | Agent | Full spec: every command, every caveat |
| `plan.html` | Human | Scan-first overview via `/impl-plan-html`; **forward edit** the sections the `plan.md` diff implies |
| `.approved`, `meta.json`, `implementation-log.json` | Lifecycle | Shared under `plans/<TICKET>/` |

Read the plan in `plan.md`; scan it in `plan.html`. Agent-only verification, release tracking, and review logs stay in markdown. Presentation tokens: `report-style.css` (inlined) and [anthropics/html-effectiveness](https://github.com/anthropics/html-effectiveness) `16-implementation-plan` / contents-rail patterns.

`runner_common.py` is the harness-neutral half of both runners: prompt collection, plan lookup, the three phase flows (`plan_phase`, `write_phase`, `review_phase` — each renders the template and hands the runner one `PhaseInvocation`), the stream loop, Orca handoff (`spawn_handoff`, writer pinned by the caller), status, `patch-log`, and the shared argv parser including every `--help` text. It reads no `CLAUDE_*`/`LITELLM_*`/`PI_*` variable: a runner describes itself with an `Adapter` (name, log root, patch-log command, review sentence) and passes in the values it read (`debug_argv(..., enabled=)`, `stream_mode(forced)`). Plan artifacts are addressed through `plan_store.PlanPaths`, never string-keyed dicts. Other files here (`plan_store.py`, `markdown_render.py`, `render_digest.py`, `automation-prompts/`, `testing.py` for shared test fixtures) do what their names say.

## Consume

Same approved plan, either adapter:

```zsh
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
pi-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
```

Move the store with `AI_WORKFLOW_HOME`.
