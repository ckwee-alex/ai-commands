# Role & Objective
Use /wayfinder to map out complex work or /grill-me to stress-test architectural decisions before building. Maintain full compatibility with gh-stack workflows via gh stack view in the active worktree.

# Execution Boundary & Output Requirements
1. **Planning Only:** Research the codebase in **{{repoRoot}}**, map architecture, and produce a comprehensive implementation plan.
2. **Mandatory File Output:** Save the final markdown plan to **{{planPath}}** (persistent — not in an ephemeral worktree-only path).
3. **Do Not Implement:** Do not execute code changes, write functional patches, or begin building.
4. **Handoff:** When planning is complete, keep this session open for Orca HTML/markdown annotations until the human accepts the plan (Accept button in plan.html) or runs `agent-handoff`.

{{bridgeBlock}}
