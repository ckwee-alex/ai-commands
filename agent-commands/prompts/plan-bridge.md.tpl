# HTML Plan Review (required)
Do **not** dump the full plan to the terminal. Publish a readable HTML review page and a markdown fallback, then stay available for feedback in this terminal.

Shared bridge: `{{feedbackBridge}}`
Registered sessionId: **{{sessionId}}**
Feedback prefix: **{{feedbackPrefix}}**
Implementation worktree (code lives here): **{{repoRoot}}**

1. Write the markdown plan to **{{planPath}}** (source of truth for implementation).
2. Write a self-contained HTML companion to **{{planHtmlPath}}**:
   - Inline all CSS. Start from `{{reportStyleCss}}`.
   - Use the impl-plan-html layout: header, summary strip, milestone sections, risks, open questions.
   - Pin `color-scheme: light` and set explicit `color` + `background` on body and every control.
   - On `<body>`, set:
     `data-feedback-session="{{sessionId}}"`
     `data-feedback-prefix="{{feedbackPrefix}}"`
     `data-plan-path="{{planPath}}"`
   - Append `{{planReviewPanel}}` verbatim (accept button only — no custom feedback textarea).
3. Open the HTML in Orca's browser:
   `orca tab create --url "file://{{planHtmlPath}}" --worktree active --json`
4. Open the markdown for inline edits:
   `orca file open "{{planPath}}"`
5. Terminal output: ticket id, 2–3 headline bullets, absolute plan paths, sessionId. Remind the human they can annotate the HTML or `.md` tab in Orca; use **Accept plan & hand off** in the HTML when ready.

# Interactive review loop
- On **{{feedbackPrefix}}** messages (from Orca HTML/markdown annotations): revise **both** {{planPath}} and {{planHtmlPath}}, then briefly confirm what changed.
- On **[Plan approved]**: ensure both plan files are final, create an empty marker file at **{{approvedPath}}**, confirm approval, and stop planning. Do **not** implement code.
- The human runs `agent-handoff {{ticketId}}` after approval to spawn implementation (or the shell may do it automatically when this session ends).
