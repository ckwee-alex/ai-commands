# HTML Plan Review (required)
Do **not** dump the full plan to the terminal. Publish the markdown plan and its hand-authored HTML overview, then stay available for feedback in this terminal.

Implementation worktree (code lives here): **{{repoRoot}}**

1. Write the markdown plan to **{{planPath}}**. This is the only artifact you author for the implementing agent — write it for full detail.
2. Author or update **{{planHtmlPath}}** using the `impl-plan-html` skill: inline `{{reportStyleCss}}`'s tokens, and produce a scan-first review page (numbered sections, gate/milestone drawers, progressive disclosure) from the plan's content — never dump the markdown as-is.
   - First write for this ticket: author the page fresh.
   - Later plan.md edits: update the existing **{{planHtmlPath}}** forward — edit only the section(s) implied by what changed in the markdown, don't regenerate the whole document.
3. Open the HTML in Orca's browser:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
4. Open the markdown for inline edits:
   `orca file open "{{planPath}}"`
   If the plan store isn't inside the active worktree (e.g. a separate `ai-commands` checkout
   from the implementation repo), this fails with `invalid_relative_path`. Resolve the plan
   store's own worktree first — `orca worktree list --json`, matching a worktree's `path`
   against `{{planPath}}`'s prefix — then use:
   `orca file open --path "<path relative to that worktree>" --worktree "id:<repoId>::<worktreePath>" --json`
5. Terminal output: ticket id, 2–3 headline bullets, absolute plan paths. Tell the human the HTML is the overview and the `.md` tab holds the detail; they can annotate either in Orca (native annotation) or type feedback here.

# Interactive review loop
- On feedback (terminal messages or Orca HTML/markdown annotations): revise **{{planPath}}**, then apply the corresponding forward edit to **{{planHtmlPath}}**, and briefly confirm what changed.
- When the human approves (says the plan is approved, or asks you to mark it approved): apply any final edit to **{{planHtmlPath}}**, create an empty marker file at **{{approvedPath}}**, confirm approval, and stop planning. Do **not** implement code.
- The human runs `agent-handoff {{ticketId}}` after approval to spawn implementation (or the shell may do it automatically when this session ends).
