# Shared feedback bridge — automation boundary

Orca automations and `agent-commands` share **one** feedback bridge:

| Consumer | Entry point | Notes |
|----------|-------------|-------|
| Confluence Reader's Digest | `~/Documents/orca-feedback-bridge/feedback_bridge.py` | Register session + `data-feedback-session` on HTML; Orca native annotation for feedback |
| agent-session-cleanup | `build_cleanup_review.py` + `feedback_bridge.py register` | Structured checkbox UI + Proceed button (not a feedback textarea) |
| agent-plan / agent-handoff | `~/Documents/agent-commands/orca_adapter.py` | Thin wrapper; **delegates to the same CLI** |

`agent-commands` must **not** fork terminal-resolution or session-registration logic.
`orca_adapter.py` only shells out to `feedback_bridge.py` and `orca` — same commands automations use.

When changing bridge behaviour, edit `orca-feedback-bridge/feedback_bridge.py` once.
Automations and agent-commands both pick it up.

## HTML feedback contract

1. `feedback_bridge.py ensure-running` then `register --worktree active --label <name> --prefix "[...]" --json`
2. Set `data-feedback-session` and `data-feedback-prefix` on `<body>` in generated HTML
3. Human uses **Orca native HTML/markdown annotation** for revisions — do not embed custom feedback textareas
4. `agent-plan` may append `plan-review-panel.html` for the structured **Accept plan** handoff only
