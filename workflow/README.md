# AI workflow

Shared workflow contract for `agent-commands` and `claude-commands`.

## Layout

- `house-rules/plan.md` — planning skills and lifecycle rules
- `house-rules/write.md` — implementation and testing rules
- `house-rules/review.md` — read-only review and convergence rules
- `plan_store.py` — shared ticket paths, metadata, and implementation log
- `report-style.css` — canonical stylesheet inlined into local report HTML
- `markdown_render.py` — shared markdown-to-HTML renderer (stdlib only, no build step); `plan.html` is hand-authored, not generated from this
- `render_digest.py` — generates a scan-first digest HTML page from digest Markdown, using `markdown_render.py`
- `automation-prompts/` — durable source for the live Orca automation prompts
- `plans/<TICKET>/` — shared plans, approval markers, metadata, and implementation logs

Both adapters prepend the relevant house rules to their own binary-specific prompt.
Set `AI_WORKFLOW_HOME` before sourcing either command file to relocate this directory.

`plan.md` is the only authored-for-the-agent artifact and is written in full: every command,
every caveat. `plan.html` is hand-authored beside it via `/impl-plan-html` for a human
reviewer and deliberately carries less — the two artifacts have different audiences, not
different content. `plan.html` is updated forward as `plan.md` changes: edit the section(s)
implied by the diff, don't regenerate the whole document.

Drawer sections turn risk/decision rows, top-level bullets, or subsections into collapsed
review items. Milestone/gate sequences keep names visible while responsibilities and PR
links open on demand, without surfacing review/merge status. Agent-only verification
commands, mechanical release tracking, and internal review logs stay in `plan.md` and are
omitted from the human overview. Read the plan in `plan.md`; scan it in `plan.html`.

Presentation follows [anthropics/html-effectiveness](https://github.com/anthropics/html-effectiveness)
— `16-implementation-plan` for the eyebrow/context header, milestone sequence, numbered
section heads, and severity treatments, and `17-pr-writeup`/`12-incident-report` for the
sticky contents rail. Sections are separated by space rather than boxed, and navigation
sits in a quiet rail beside the content instead of link strips above it.

The page stays self-contained: no external assets, stable heading anchors, and an omitted
section is also removed from the contents rail.

An approved plan can be consumed by either adapter:

```zsh
agent-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-write --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
agent-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
claude-review --plan ~/Documents/ai-commands/workflow/plans/LOAN-12345/plan.md
```

Handoffs use their own writer by default and can select the other adapter:

```zsh
agent-handoff --runner claude LOAN-12345
claude-handoff --runner agent LOAN-12345
```
