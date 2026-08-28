# Shared planning rules

## Scope

- Planning only: research and produce the requested plan artifacts. Do not implement production changes.
- Treat `plan.md` as the source of truth and `plan.html` as its review companion.
- Keep durable detail in the artifacts and terminal output concise.

## Inputs

- When the plan is keyed to a ticket id and an issue-tracker tool is available, read the ticket before planning. Do not re-derive from the prompt what the ticket already states.
- Invoke `/gh-stack` when the branch is part of a stack. Preserve active stacked-branch constraints and record them in the plan.

## Skills — invoke on these conditions, not on judgement

- The change makes an architectural choice with a viable alternative → `/grilling` to stress-test it before it reaches the plan.
- The change requires a non-trivial design decision in Java or Spring (logic varying by segment or tier, status transitions, audit trails, composable rules, wrapping an external SDK) → `/java-spring-patterns`. Decide the pattern here, in the plan, not mid-implementation.
- The change crosses a service, Temporal, Kafka, or SQS boundary → `/distributed-systems-patterns`.
- Producing the HTML companion → `/impl-plan-html`.

Work spanning more than one agent session is a `/wayfinder` job, but that skill is human-invoked only. Say so and stop rather than attempting it here.

## Plan contents

Every plan states, explicitly:

1. Blast radius — the packages, endpoints, and consumers the change touches.
2. Feature-flag state — which flags gate the change, and the behaviour under each.
3. Verification — how the change will be proven, in proportion to its risk.
4. Rollback — how the change is backed out if it misbehaves in production.
5. Open questions — anything unresolved, named rather than assumed.

## Lifecycle

- Stay available for terminal or Orca annotation feedback.
- Revise both artifacts after feedback.
- Create `.approved` only after explicit human approval, then stop planning.
