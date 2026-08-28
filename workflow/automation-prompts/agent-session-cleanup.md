# Weekly agent-session cleanup

Build a review surface for stale local Git work and AI-agent sessions. The Python tool is the
source of truth for discovery, grouping, sidecars, age thresholds, HTML behavior, and deletion.

1. Run:
   `python3 /Users/cwee/Documents/workspace_cleanup/build_cleanup_review.py build --spec /Users/cwee/Documents/workspace_cleanup/cleanup-spec.json`
2. Open the emitted `workspace-cleanup-review-YYYY-MM-DD.html` in Orca's embedded browser.
3. Report only the item count, estimated reclaimable space, HTML path, and manifest path.
4. Tell the human to filter and adjust the checklist, then copy the generated `apply` command
   back to a terminal.

The review run ends after publishing the checklist. Deletion happens only when the human
explicitly runs or approves the exported `apply` command.
