# Shared feedback bridge — automation boundary

Orca automations and `agent-commands` share **one** feedback bridge:

| Consumer | Entry point | Notes |
|----------|-------------|-------|
| Confluence Reader's Digest | `~/Documents/orca-feedback-bridge/feedback_bridge.py` | Unchanged — automation prompt calls CLI directly |
| agent-session-cleanup | `build_cleanup_review.py` + `feedback_bridge.py register` | Unchanged |
| agent-plan / agent-handoff | `~/Documents/agent-commands/orca_adapter.py` | Thin wrapper; **delegates to the same CLI** |

`agent-commands` must **not** fork terminal-resolution or session-registration logic.
`orca_adapter.py` only shells out to `feedback_bridge.py` and `orca` — same commands automations use.

When changing bridge behaviour, edit `orca-feedback-bridge/feedback_bridge.py` once.
Automations and agent-commands both pick it up.
