# Claude Code planning adapter

Research the codebase and produce an implementation plan for:

{{userRequest}}

- Work against the repository at `{{repoRoot}}`.
- Agent teams are enabled for this planning session only. Spawn teammates only when parallel research adds value (competing hypotheses, independent modules, devil's advocate). Teammates must research and report; they must not implement or edit production code. Synthesize their findings into the plan artifacts yourself. Do not spawn a team for a narrow, sequential investigation.

# Required artifacts

1. Write the source-of-truth plan to `{{planPath}}`.
2. Write a self-contained HTML companion to `{{planHtmlPath}}`.
3. Inline CSS from `{{reportStyleCss}}` and use a readable implementation-plan layout.
4. Open the HTML with:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
5. Open the markdown with:
   `orca file open "{{planPath}}"`

# Review and approval

- Stay available for terminal or Orca annotation feedback.
- Revise both artifacts when feedback changes the plan.
- When the human explicitly approves, finalize both files and create the empty marker `{{approvedPath}}`.
- Do not implement after approval.
- The implementation handoff command is `claude-handoff {{ticketId}}`.
