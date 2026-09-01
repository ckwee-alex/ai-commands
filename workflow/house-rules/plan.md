# Shared planning rules

## Scope

- Planning only: research and produce the requested plan artifacts. Do not implement production changes.
- Author `plan.md` for the implementing agent: full detail, every command, every caveat.
  Hand-author `plan.html` beside it via `/impl-plan-html` — a scan-first overview for the
  human, showing less per section on purpose. Update it forward when `plan.md` changes: edit
  the section(s) implied by the diff, don't regenerate the whole document. Do not thin the
  markdown to make the page read better.
- Keep durable detail in the artifacts and terminal output concise.

## Inputs

- When the plan is keyed to a ticket id and an issue-tracker tool is available, read the ticket before planning. Do not re-derive from the prompt what the ticket already states.
- Invoke `/gh-stack` when the branch is part of a stack. Preserve active stacked-branch constraints and record them in the plan.
- Treat a causal or historical claim from a ticket or linked doc — a migration, deploy, or rollout *caused* code behavior X — as unverified until checked against `git log --follow`/`git blame` on the file(s) it names. Code is the source of truth for what the code does or did; a source's own labeled hypothesis does not become fact by being repeated next to a code observation. When they diverge, say so and cite each separately rather than merging them into one stated fact.
- The same applies to any reviewer-asserted claim about current system behavior — not just a pasted screenshot, table, or diagram, but a plain statement in feedback text ("X is always true," "a user can't reach Y without Z"). Verify it against the actual code before accepting it into the plan; reproduce it once confirmed (citing the specific guard/call site), correct and flag it if it isn't, rather than taking a domain claim on authority alone. A verification pass here can change a risk's stated severity or resolve it outright — when it does, say so explicitly rather than silently updating the number.

## Skills — invoke on these conditions, not on judgement

- The change makes an architectural choice with a viable alternative → `/grilling` to stress-test it before it reaches the plan.
- The change requires a non-trivial design decision in Java or Spring (logic varying by segment or tier, status transitions, audit trails, composable rules, wrapping an external SDK) → `/java-spring-patterns`. Decide the pattern here, in the plan, not mid-implementation.
- The change crosses a service, Temporal, Kafka, or SQS boundary → `/distributed-systems-patterns`.

The HTML companion is agent-authored via `/impl-plan-html`: numbered sections, a sticky
contents rail, and progressive disclosure. For milestone or gate sequences, keep names
visible while responsibilities and related PR links open on demand in a drawer — never
surface live PR/review status or CI state in the overview; that stays in `plan.md`. Omit
mechanical verification and internal review-log detail from the human overview the same way.

Work spanning more than one agent session is out of scope for a single plan. Say so, plan the first coherent slice, and name what is deferred.

## Plan contents

Every plan states, explicitly:

1. Blast radius — the packages, endpoints, and consumers the change touches.
2. Feature-flag state — which flags gate the change, and the behaviour under each.
3. Verification — how the change will be proven, in proportion to its risk.
4. Rollback — how the change is backed out if it misbehaves in production. State rollback per workstream when a ticket bundles more than one kind of change (a mechanical flag/dead-code cleanup has no toggle to fall back on once the flag is deleted; new flagged behavior does) — one rollback story should not stand in for both. When a ticket bundles a cleanup with new behavior-changing logic, recommend sequencing them as separate PRs, cleanup first, so a regression in either is easy to isolate.
5. Open questions — anything unresolved, named rather than assumed. When an open question or risk hinges on how often something actually happens in production (a missing record, an edge case, a data shape), name the concrete data source needed to check it — table/collection name, key fields, filter, sort — not just that it should be confirmed. Trace it from the actual repository code (the repository/DAO call site), not from memory or convention.

## Lifecycle

- Stay available for terminal or Orca annotation feedback.
- After feedback, revise `plan.md`, then apply the corresponding forward edit to `plan.html`.
- When asked what a named non-engineering audience (PM, product, business stakeholder) should
  know, answer in plain English immediately, in the terminal response — don't wait to be asked
  to simplify. Pull the substance from the plan's existing sections rather than re-deriving it;
  this is the same plain-language bar `plan.html` holds for reviewers, applied to an ad hoc
  chat answer instead of the HTML artifact.
- Create `.approved` only after explicit human approval, then stop planning.
