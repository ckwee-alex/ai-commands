# Claude Code planning adapter

Research the codebase and produce an implementation plan for:

{{userRequest}}

- Work against the repository at `{{repoRoot}}`.
- Agent teams are enabled for this planning session only. Spawn teammates only when parallel research adds value (competing hypotheses, independent modules, devil's advocate). Teammates must research and report; they must not implement or edit production code. Synthesize their findings into the plan artifacts yourself. Do not spawn a team for a narrow, sequential investigation.

# Required artifacts

1. Write the plan to `{{planPath}}`. This is the only artifact you author.
2. Generate the review page — it is derived from the markdown, never hand-written:
   `python3 {{workflowHome}}/render_plan.py --plan "{{planPath}}"`
3. Open the review page with:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
4. Open the markdown with:
   `orca file open "{{planPath}}"`

# Review and approval

- Stay available for terminal or Orca annotation feedback.
- On feedback, revise `{{planPath}}` and re-run the renderer.
- When the human explicitly approves, re-render once more and create the empty marker `{{approvedPath}}`.
- Do not implement after approval.
- The implementation handoff command is `claude-handoff {{ticketId}}`.
