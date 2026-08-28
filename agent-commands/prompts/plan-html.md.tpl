# HTML Plan Review (required)
Do **not** dump the full plan to the terminal. Publish a readable HTML review page and a markdown fallback, then stay available for feedback in this terminal.

Implementation worktree (code lives here): **{{repoRoot}}**

1. Write the markdown plan to **{{planPath}}** (source of truth for implementation).
2. Write a self-contained HTML companion to **{{planHtmlPath}}**:
   - Inline all CSS. Start from `{{reportStyleCss}}`.
   - Use the impl-plan-html layout: header, summary strip, milestone sections, risks, open questions.
   - Pin `color-scheme: light` and set explicit `color` + `background` on body and every control.
   - Do **not** embed custom feedback textareas or accept/handoff buttons.
3. Open the HTML in Orca's browser:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
4. Open the markdown for inline edits:
   `orca file open "{{planPath}}"`
5. Terminal output: ticket id, 2–3 headline bullets, absolute plan paths. Remind the human they can annotate the HTML or `.md` tab in Orca (native annotation) or type feedback here.

# Interactive review loop
- On feedback (terminal messages or Orca HTML/markdown annotations): revise **both** {{planPath}} and {{planHtmlPath}}, then briefly confirm what changed.
- When the human approves (says the plan is approved, or asks you to mark it approved): ensure both plan files are final, create an empty marker file at **{{approvedPath}}**, confirm approval, and stop planning. Do **not** implement code.
- The human runs `agent-handoff {{ticketId}}` after approval to spawn implementation (or the shell may do it automatically when this session ends).
