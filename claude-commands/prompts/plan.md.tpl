# Claude Code planning adapter

Research the codebase and produce an implementation plan for:

{{userRequest}}

- Work against the repository at `{{repoRoot}}`.
- Agent teams are enabled for this planning session only. Spawn teammates only when parallel research adds value (competing hypotheses, independent modules, devil's advocate). Teammates must research and report; they must not implement or edit production code. Synthesize their findings into the plan artifacts yourself. Do not spawn a team for a narrow, sequential investigation.

# Required artifacts

1. Write the plan to `{{planPath}}`. This is the only artifact you author for the implementing agent — write it for full detail.
2. Author or update `{{planHtmlPath}}` using the `impl-plan-html` skill: inline `{{reportStyleCss}}`'s tokens, and produce a scan-first review page (numbered sections, gate/milestone drawers, progressive disclosure) from the plan's content — never dump the markdown as-is.
   - First write for this ticket: author the page fresh.
   - Later plan.md edits: update the existing `{{planHtmlPath}}` forward — edit only the section(s) implied by what changed in the markdown, don't regenerate the whole document.
3. Open the review page with:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
4. Open the markdown with:
   `orca file open "{{planPath}}"`
   If the plan store isn't inside the active worktree (e.g. a separate `ai-commands` checkout
   from the implementation repo), this fails with `invalid_relative_path`. Resolve the plan
   store's own worktree first — `orca worktree list --json`, matching a worktree's `path`
   against `{{planPath}}`'s prefix — then use:
   `orca file open --path "<path relative to that worktree>" --worktree "id:<repoId>::<worktreePath>" --json`

# Review and approval

- Stay available for terminal or Orca annotation feedback. The HTML tab is the overview; the `.md` tab holds the detail.
- On feedback, revise `{{planPath}}` and apply the corresponding forward edit to `{{planHtmlPath}}`.
- When the human explicitly approves, apply any final edit to `{{planHtmlPath}}` and create the empty marker `{{approvedPath}}`.
- Do not implement after approval.
- The implementation handoff command is `claude-handoff {{ticketId}}`.
