# agent-commands

Personal shell toolkit that routes five commands to `cursor-agent` with shared prompts, plan storage, Orca terminal handoff, and implementation tracking.

Source from `~/.zshrc`:

```bash
[[ -f "$HOME/Documents/ai-commands/agent-commands/agent-commands.zsh" ]] && source "$HOME/Documents/ai-commands/agent-commands/agent-commands.zsh"
```

## Commands

| Command | Role |
|---------|------|
| `agent-plan` | Research + write `plan.md`, render `plan.html`; stay in terminal for review |
| `agent-write` | Implement from spec or `--plan` path |
| `agent-review` | Read-only code review loop |
| `agent-handoff` | Spawn `agent-write` or `claude-write` in a new Orca terminal after `.approved` |
| `agent-plan-status` | Diagnostics: artifacts, running PIDs, stream logs |

### Typical flow

```
agent-plan LOAN-14770
  → interactive cursor-agent in Orca
  → plan.md written, plan.html overview rendered from it; HTML opened in Orca browser
  → scan the HTML, read detail in the .md tab; annotate either or type feedback in terminal
  → agent creates .approved
  → agent-handoff (or auto-handoff)
  → orca_adapter spawns agent-write in new terminal
  → agent patches implementation-log.json as PRs land
```

Feedback during planning: **Orca native HTML/markdown annotation** or **terminal messages**. The
HTML carries the overview, so detail-level annotation belongs on the `.md` tab; heading anchors
match between the two. Approval is an empty `.approved` marker file beside the plan.

## Layout

```
agent-commands/
  agent-commands.zsh      shell entry (five functions → agent_runner.py)
  agent_runner.py         unified CLI dispatcher
  plan_store.py           paths, ticket resolution, meta + implementation log
  plan_lifecycle.py       plan workflow (start, post, handoff validation)
  plan_status.py          agent-plan-status diagnostics
  cursor_dispatch.py      interactive vs stream routing
  cursor_stream.py        stream-json renderer (automations / non-TTY)
  orca_adapter.py         spawn-write handoff via Orca terminal API
  cli_parse.py            argparse for shell commands
  prompt_render.py        {{variable}} template rendering
  prompts/                workflow prompts (.md + .tpl)
  test_plan_store.py      unit tests
```

Java layout/convention tools live separately in `~/Documents/java-tools/`.

## Plan store

Both toolkits use `~/Documents/ai-commands/workflow/plans/<TICKET>/`. Override the shared
root for both with `AI_WORKFLOW_HOME`.

Shared implementation, review, and planning rules live under
`~/Documents/ai-commands/workflow/house-rules/`; adapter-specific instructions remain in
each toolkit's `prompts/` directory.

| File | Purpose |
|------|---------|
| `plan.md` | Source of truth for implementation, and the artifact the agent reads — full detail |
| `plan.html` | Hand-authored human review overview (via `impl-plan-html`), kept in forward sync with `plan.md`; edit directly, do not regenerate |
| `.approved` | Empty marker = plan approved |
| `meta.json` | Lifecycle only: `ticketId`, `repoRoot`, `branch`, `store`, `updatedAt` |
| `implementation-log.json` | PR/step tracking during implementation |
| `agent-run-*.log` | Stream-mode run output (gitignored) |

### Implementation log

`agent-write --plan` injects paths and patch instructions into the prompt. After milestones:

```bash
python3 ~/Documents/ai-commands/agent-commands/plan_store.py patch-implementation-log \
  --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md \
  --json '{"step1Status":"merged-pr-99","pr99":"https://github.com/..."}'
```

`write_meta()` keeps `meta.json` thin and auto-migrates stray tracking keys into `implementation-log.json`.

## Environment

| Variable | Default | Effect |
|----------|---------|--------|
| `AGENT_COMMANDS_HOME` | `~/Documents/ai-commands/agent-commands` | Toolkit root |
| `AI_WORKFLOW_HOME` | `~/Documents/ai-commands/workflow` | Shared rules and plan artifacts for both adapters |
| `AGENT_COMMANDS_FORCE_STREAM` | unset | Always use stream mode |
| `AGENT_COMMANDS_STREAM_LOG` | unset | Set by `agent-plan` in stream mode |
| `AGENT_COMMANDS_QUIET` | unset | Suppress one-line hints |
| `CURSOR_AGENT_BIN` | `cursor-agent` | Agent binary |
| `ORCA_BIN` | `orca` | Orca CLI for handoff |

## cursor-agent modes

| Mode | When | Behavior |
|------|------|----------|
| Interactive | Real TTY in Orca terminal | Native `cursor-agent` REPL on `/dev/tty` |
| Stream | Non-TTY or `AGENT_COMMANDS_FORCE_STREAM=1` | `cursor_stream.py` renders JSON events; logs to `agent-run-*.log` |

## Shared HTML stylesheet

Canonical copy: `~/Documents/ai-commands/workflow/report-style.css`. Plan, digest, and
cleanup renderers inline that file directly; there is no adapter-local copy.

Inline it into generated HTML — Orca opens `file://` URLs and cannot load external CSS reliably.

Layout idioms come from [anthropics/html-effectiveness](https://github.com/anthropics/html-effectiveness):
the plan overview follows `16-implementation-plan` (eyebrow/context header, numbered
sections, milestone sequence, and severity treatments) and `17-pr-writeup` (sticky
contents rail). Review depth uses native `<details>` drawers; the page remains
self-contained and script-free.

## Related Orca automations

| Automation | Feedback | HTML style |
|------------|----------|------------|
| Confluence Reader's Digest | Orca annotation + digest terminal | `report-style.css` |
| agent-session-cleanup | Copy apply command from review HTML | `report-style.css` |
| agent-plan (this toolkit) | Orca annotation + planning terminal | `report-style.css` |

Durable automation prompts live in `workflow/automation-prompts/`. Update those files and
the corresponding Orca automation together; generated HTML is never the template for the
next run.
