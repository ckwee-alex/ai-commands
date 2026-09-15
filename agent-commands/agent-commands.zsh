# agent-plan / agent-write / agent-review / agent-handoff — Orca cursor-agent routing
# Source from ~/.zshrc:
#   [[ -f "$HOME/Documents/agent-commands/agent-commands.zsh" ]] && source "$HOME/Documents/agent-commands/agent-commands.zsh"
#
# Feedback bridge: automations (Confluence digest, session-cleanup) call
# ~/Documents/orca-feedback-bridge/feedback_bridge.py directly. agent-commands
# delegates via orca_adapter.py — see AUTOMATIONS.md.

: "${AGENT_COMMANDS_HOME:=${AGENT_PLAN_WRITE_HOME:-$HOME/Documents/agent-commands}}"
: "${ORCA_FEEDBACK_BRIDGE:=$HOME/Documents/orca-feedback-bridge/feedback_bridge.py}"
AGENT_COMMANDS_VERSION=2026-08-12.3
# documents (default) = ~/Documents/agent-commands/plans/<TICKET>/  — survives worktree deletion
# repo                  = docs/plans/<TICKET>/ under the current repo worktree
: "${AGENT_PLAN_STORE:=documents}"

_agent_cmds_hint() {
    [[ -n "$AGENT_PLAN_QUIET" ]] && return 0
    print -u2 -- "$1"
}

_agent_cmds_usage() {
    local cmd="$1"
    case "$cmd" in
        agent-plan)
            cat <<'EOF'
Usage: agent-plan [options] [--ticket TICKET] [prompt...]

Architectural planning (cursor-agent --plan). Writes plan.md + plan.html, opens HTML
review in Orca, and stays available for browser feedback via the local bridge.

Options:
  --ticket TICKET       Jira ticket id (e.g. LOAN-12345); also parsed from Jira URLs
  --prompt-file PATH    Read planning prompt from a file (safe for parentheses, quotes, etc.)
  --no-handoff          Plan/review only; do not spawn agent-write when approved
  --replan              Clear approval and start a fresh planning session
  -h, --help            Show this help

Ticket ID is inferred from the prompt (Jira URL or LOAN-12345 token) or current branch
when omitted.

IMPORTANT — shell quoting:
  Long prompts with (parentheses), $variables, or ! history must be quoted or passed via
  --prompt-file / stdin. Unquoted text makes zsh fail before agent-plan runs:
    zsh: parse error near ')'

Examples:
  agent-plan --ticket LOAN-14770 --prompt-file ~/notes/escrow-groom.md
  agent-plan --ticket LOAN-14770 <<'EOF'
  Impact analysis for escrow disbursement (SQS consumer) ...
  EOF
  agent-plan 'https://moneylion.atlassian.net/browse/LOAN-14770. Pre-groom notes: ...'

Plan storage (AGENT_PLAN_STORE):
  documents  ~/Documents/agent-commands/plans/<TICKET>/  [default]
  repo       docs/plans/<TICKET>/ in the current worktree

Related: agent-handoff [TICKET]   agent-write [--plan PATH] [prompt...]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-handoff)
            cat <<'EOF'
Usage: agent-handoff [TICKET]

Spawn agent-write for an already-approved plan (no planner re-entry).
Requires plan.md and .approved under the configured plan store.

Ticket ID is inferred from the current branch when omitted.

Related: agent-plan --help   agent-write --help
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-write)
            cat <<'EOF'
Usage: agent-write [options] [prompt...]

Implementation agent (cursor-agent, claude-sonnet-5-max). Implements approved plans
and drafts PRs via /implement. Writes tests via /create-tests.

Options:
  --plan PATH    Load an approved plan from PATH (also prepends implement prompt)
  -h, --help     Show this help

Examples:
  agent-write 'Implement the refund status endpoint'
  agent-write --plan ~/Documents/agent-commands/plans/LOAN-12345/plan.md

Related: agent-plan [TICKET]   agent-handoff [TICKET]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
        agent-review)
            cat <<'EOF'
Usage: agent-review [prompt...]

Code review & audit (cursor-agent, claude-opus-5-thinking-max). Read-only quality
gate with convergence rule — approves when code is good enough to stop the loop.
Audits tests against /create-tests when test files are in scope.

Runs /code-review with gh stack view by default when no extra prompt is given.

Options:
  -h, --help     Show this help

Related: agent-plan [TICKET]   agent-write [--plan PATH] [prompt...]
Set AGENT_PLAN_QUIET=1 to hide one-line hints.
EOF
            ;;
    esac
}

_agent_cmds_is_ticket() {
    [[ "$1" =~ '^[A-Z][A-Z0-9]+-[0-9]+$' ]]
}

_agent_cmds_resolve_ticket() {
    local ticket_flag=""
    local -a rest=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --ticket)
                ticket_flag="$2"
                shift 2
                ;;
            *)
                rest+=("$1")
                shift
                ;;
        esac
    done
    local -a py_args=(resolve-ticket)
    [[ -n "$ticket_flag" ]] && py_args+=(--ticket "$ticket_flag")
    py_args+=("${rest[@]}")
    python3 "${AGENT_COMMANDS_HOME}/plan_store.py" "${py_args[@]}" 2>/dev/null
}

_agent_cmds_load_plan_paths() {
    local ticket_id="$1"
    local ctx
    if ! ctx="$(python3 "${AGENT_COMMANDS_HOME}/plan_store.py" context "$ticket_id" 2>&1)"; then
        echo "$ctx" >&2
        return 1
    fi
    typeset -g AGENT_PLAN_DIR="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["planDir"])')"
    typeset -g AGENT_PLAN_PATH="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["planPath"])')"
    typeset -g AGENT_PLAN_HTML_PATH="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["planHtmlPath"])')"
    typeset -g AGENT_PLAN_APPROVED_PATH="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["approvedPath"])')"
    typeset -g AGENT_PLAN_META_PATH="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["metaPath"])')"
    typeset -g AGENT_PLAN_ABS_PATH="$AGENT_PLAN_PATH"
    typeset -g AGENT_PLAN_HTML_ABS_PATH="$AGENT_PLAN_HTML_PATH"
    typeset -g AGENT_PLAN_REPO_ROOT="$(printf '%s' "$ctx" | python3 -c 'import json,sys; print(json.load(sys.stdin)["repoRoot"])')"
}

_agent_cmds_write_meta() {
    local ticket_id="$1"
    python3 "${AGENT_COMMANDS_HOME}/plan_store.py" write-meta "$ticket_id"
}

# Delegates to orca_adapter.py → feedback_bridge.py CLI (same path automations use).
_agent_cmds_bridge_register() {
    local label="$1"
    local prefix="$2"

    if [[ ! -f "$ORCA_FEEDBACK_BRIDGE" ]]; then
        echo "-> Warning: feedback bridge not found at ${ORCA_FEEDBACK_BRIDGE}; HTML feedback disabled." >&2
        return 1
    fi

    if [[ ! -f "${AGENT_COMMANDS_HOME}/orca_adapter.py" ]]; then
        echo "-> Warning: orca_adapter.py not found; HTML feedback disabled." >&2
        return 1
    fi

    local reg_json
    if ! reg_json="$(
        python3 "${AGENT_COMMANDS_HOME}/orca_adapter.py" bridge-register \
            --worktree "$(pwd)" \
            --label "$label" \
            --prefix "$prefix" 2>&1
    )"; then
        echo "-> Warning: feedback bridge register failed: ${reg_json}" >&2
        return 1
    fi

    AGENT_PLAN_SESSION_ID="$(
        printf '%s' "$reg_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("sessionId",""))' 2>/dev/null
    )"
    if [[ -z "$AGENT_PLAN_SESSION_ID" ]]; then
        echo "-> Warning: could not parse feedback bridge sessionId." >&2
        return 1
    fi

    local terminal_handle
    terminal_handle="$(
        printf '%s' "$reg_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("terminalHandle",""))' 2>/dev/null
    )"
    if [[ -n "$terminal_handle" ]]; then
        echo "-> Feedback bridge registered (terminal ${terminal_handle})"
    else
        echo "-> Feedback bridge registered"
    fi
    return 0
}

_agent_cmds_spawn_implementation() {
    local ticket_id="$1"
    local plan_path="$2"

    if [[ ! -f "$plan_path" ]]; then
        echo "-> Plan file not found at ${plan_path}; skipping automatic handoff." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 0
    fi

    if ! orca status --json >/dev/null 2>&1; then
        echo "-> Orca is not running; skipping automatic handoff." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 0
    fi

    if [[ ! -f "${AGENT_COMMANDS_HOME}/orca_adapter.py" ]]; then
        echo "Error: orca_adapter.py not found at ${AGENT_COMMANDS_HOME}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Spawning implementation agent in a new Orca terminal..."
    local spawn_json handle
    if ! spawn_json="$(
        python3 "${AGENT_COMMANDS_HOME}/orca_adapter.py" spawn-write \
            --ticket "$ticket_id" \
            --plan "$plan_path" 2>&1
    )"; then
        echo "Error: ${spawn_json}" >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    handle="$(
        printf '%s' "$spawn_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("terminalHandle",""))' 2>/dev/null
    )"
    if [[ -z "$handle" ]]; then
        echo "Error: Could not parse Orca terminal handle." >&2
        echo "   Run manually: agent-write --plan '${plan_path}'" >&2
        return 1
    fi

    echo "-> Handoff sent to Orca terminal ${handle}"
}

# Hand off an already-approved plan to agent-write (no planner re-entry).
agent-handoff() {
    _agent_cmds_hint "hint: agent-handoff [TICKET]  ·  agent-handoff --help"

    local TICKET_ID=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -h|--help)
                _agent_cmds_usage agent-handoff
                return 0
                ;;
            -*)
                echo "Error: unknown option: $1 (try agent-handoff --help)" >&2
                return 1
                ;;
            *)
                TICKET_ID="$1"
                shift
                break
                ;;
        esac
    done

    if [[ -z "$TICKET_ID" ]] && ! TICKET_ID="$(_agent_cmds_resolve_ticket)"; then
        read -r "TICKET_ID?Enter ticket ID (e.g., LOAN-12345): "
        if [[ -z "$TICKET_ID" ]]; then
            echo "Error: A ticket ID is required." >&2
            return 1
        fi
    fi

    _agent_cmds_load_plan_paths "$TICKET_ID" || return 1

    echo "-> Implementation worktree: ${AGENT_PLAN_REPO_ROOT}"
    echo "-> Plan store (${AGENT_PLAN_STORE}): ${AGENT_PLAN_ABS_PATH%/*}"

    if [[ ! -f "$AGENT_PLAN_PATH" ]]; then
        echo "Error: Plan not found at ${AGENT_PLAN_PATH}" >&2
        echo "   Run agent-plan ${TICKET_ID} first." >&2
        return 1
    fi

    if [[ ! -f "$AGENT_PLAN_APPROVED_PATH" ]]; then
        echo "Error: Plan not approved yet (missing ${AGENT_PLAN_APPROVED_PATH})." >&2
        echo "   Approve in the HTML review panel, or agent-plan --replan ${TICKET_ID} to continue planning." >&2
        return 1
    fi

    _agent_cmds_spawn_implementation "$TICKET_ID" "$AGENT_PLAN_ABS_PATH"
}

# 1. ARCHITECTURAL PLANNING (GPT-5.6 Sol - Maximum Reason Step Budget)
agent-plan() {
    if ! typeset -f _agent_cmds_bridge_register >/dev/null 2>&1; then
        echo "Error: stale agent-commands shell session. Run: source ~/.zshrc" >&2
        return 1
    fi

    _agent_cmds_hint "hint: quote long prompts, or use --prompt-file / stdin  ·  agent-plan --help"

    local TICKET_ID=""
    local AUTO_HANDOFF=1
    local FORCE_REPLAN=0
    local SESSION_ID=""
    local PROMPT_FILE=""
    local -a PLAN_ARGS=()

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --no-handoff)
                AUTO_HANDOFF=0
                shift
                ;;
            --replan)
                FORCE_REPLAN=1
                shift
                ;;
            --ticket)
                TICKET_ID="$2"
                shift 2
                ;;
            --prompt-file)
                PROMPT_FILE="$2"
                shift 2
                ;;
            -h|--help)
                _agent_cmds_usage agent-plan
                return 0
                ;;
            -*)
                echo "Error: unknown option: $1 (try agent-plan --help)" >&2
                return 1
                ;;
            *)
                PLAN_ARGS+=("$1")
                shift
                ;;
        esac
    done

    if [[ -n "$PROMPT_FILE" ]]; then
        if [[ ! -f "$PROMPT_FILE" ]]; then
            echo "Error: prompt file not found: ${PROMPT_FILE}" >&2
            return 1
        fi
        PLAN_ARGS+=("$(<"$PROMPT_FILE")")
    fi

    if [[ ${#PLAN_ARGS[@]} -eq 0 ]] && [[ ! -t 0 ]]; then
        local stdin_prompt
        stdin_prompt="$(cat)"
        if [[ -n "$stdin_prompt" ]]; then
            PLAN_ARGS=("$stdin_prompt")
        fi
    fi

    if [[ -z "$TICKET_ID" ]]; then
        if TICKET_ID="$(_agent_cmds_resolve_ticket "${PLAN_ARGS[@]}")"; then
            echo "-> Resolved ticket ID: ${TICKET_ID}"
        else
            read -r "TICKET_ID?Enter ticket ID (e.g., LOAN-12345): "
            if [[ -z "$TICKET_ID" ]]; then
                echo "Error: A ticket ID is required to generate the plan structure." >&2
                return 1
            fi
        fi
    fi

    if ! _agent_cmds_is_ticket "$TICKET_ID"; then
        echo "Error: '${TICKET_ID}' is not a valid ticket id (expected LOAN-12345)." >&2
        echo "   Use --ticket LOAN-12345 or include a Jira browse URL in the prompt." >&2
        return 1
    fi

    _agent_cmds_load_plan_paths "$TICKET_ID" || return 1
    local PLAN_DIR="$AGENT_PLAN_DIR"
    local PLAN_PATH="$AGENT_PLAN_PATH"
    local PLAN_HTML_PATH="$AGENT_PLAN_HTML_PATH"
    local PLAN_APPROVED_PATH="$AGENT_PLAN_APPROVED_PATH"
    local PLAN_ABS_PATH="$AGENT_PLAN_ABS_PATH"
    local PLAN_HTML_ABS_PATH="$AGENT_PLAN_HTML_ABS_PATH"

    if [[ -f "$PLAN_APPROVED_PATH" && $FORCE_REPLAN -eq 0 ]]; then
        echo "-> Approved plan already exists for ${TICKET_ID}."
        echo "-> Plan store (${AGENT_PLAN_STORE}): ${PLAN_ABS_PATH%/*}"
        echo "-> Implementation worktree: ${AGENT_PLAN_REPO_ROOT}"
        if [[ $AUTO_HANDOFF -eq 1 ]]; then
            agent-handoff "$TICKET_ID"
            return $?
        fi
        echo "   Run agent-handoff ${TICKET_ID} to spawn implementation, or agent-plan --replan ${TICKET_ID} to plan again."
        return 0
    fi

    mkdir -p "$PLAN_DIR"
    _agent_cmds_write_meta "$TICKET_ID"
    echo "-> Plan store (${AGENT_PLAN_STORE}): ${PLAN_ABS_PATH%/*}"
    echo "-> Implementation worktree: ${AGENT_PLAN_REPO_ROOT}"

    if [[ $FORCE_REPLAN -eq 1 ]]; then
        rm -f "$PLAN_APPROVED_PATH"
        echo "-> Replanning: cleared approval marker at ${PLAN_APPROVED_PATH}"
    fi

    _agent_cmds_bridge_register "agent-plan:${TICKET_ID}" "[Plan feedback]" && \
        SESSION_ID="$AGENT_PLAN_SESSION_ID"

    local BRIDGE_BLOCK=""
    if [[ -n "$SESSION_ID" ]]; then
        BRIDGE_BLOCK="# HTML Plan Review & Feedback Bridge (required)
Do **not** dump the full plan to the terminal. Publish a readable HTML review page and a markdown fallback, then stay available for feedback in this terminal.

Shared bridge: \`${ORCA_FEEDBACK_BRIDGE}\`
Registered sessionId: **${SESSION_ID}**
Feedback prefix: **[Plan feedback]**
Implementation worktree (code lives here): **${AGENT_PLAN_REPO_ROOT}**

1. Write the markdown plan to **${PLAN_ABS_PATH}** (source of truth for implementation).
2. Write a self-contained HTML companion to **${PLAN_HTML_ABS_PATH}**:
   - Inline all CSS. Start from \`$HOME/Documents/orca-feedback-bridge/report-style.css\`.
   - Use the impl-plan-html layout: header, summary strip, milestone sections, risks, open questions.
   - Pin \`color-scheme: light\` and set explicit \`color\` + \`background\` on body and every control.
   - On \`<body>\`, set:
     \`data-feedback-session=\"${SESSION_ID}\"\`
     \`data-feedback-prefix=\"[Plan feedback]\"\`
     \`data-plan-path=\"${PLAN_ABS_PATH}\"\`
   - Append \`${AGENT_COMMANDS_HOME}/plan-review-panel.html\` verbatim (accept + feedback UI).
3. Open the HTML in Orca's browser:
   \`orca tab create --url \"file://${PLAN_HTML_ABS_PATH}\" --worktree active --json\`
4. Open the markdown for inline edits:
   \`orca file open \"${PLAN_ABS_PATH}\"\`
5. Terminal output: ticket id, 2–3 headline bullets, absolute plan paths, sessionId. Remind the human they can annotate the .md tab or use the HTML review panel.

# Interactive review loop
- On **[Plan feedback]** messages: revise **both** ${PLAN_ABS_PATH} and ${PLAN_HTML_ABS_PATH}, then briefly confirm what changed.
- On **[Plan approved]**: ensure both plan files are final, create an empty marker file at **${PLAN_APPROVED_PATH}**, confirm approval, and stop planning. Do **not** implement code.
- The human runs \`agent-handoff ${TICKET_ID}\` after approval to spawn implementation (or the shell may do it automatically when this session ends).

"
    fi

    local PLAN_PROMPT_CONTENT="# Role & Objective
Use /wayfinder to map out complex work or /grill-me to stress-test architectural decisions before building. Maintain full compatibility with gh-stack workflows via gh stack view in the active worktree.

# Execution Boundary & Output Requirements
1. **Planning Only:** Research the codebase in **${AGENT_PLAN_REPO_ROOT}**, map architecture, and produce a comprehensive implementation plan.
2. **Mandatory File Output:** Save the final markdown plan to **${PLAN_ABS_PATH}** (persistent — not in an ephemeral worktree-only path).
3. **Do Not Implement:** Do not execute code changes, write functional patches, or begin building.
4. **Handoff:** When planning is complete, keep this session open for HTML/browser feedback until the human approves via the review panel.

${BRIDGE_BLOCK}"

    cursor-agent --plan --model gpt-5.6-sol-max "$PLAN_PROMPT_CONTENT" "${PLAN_ARGS[@]}"
    local plan_exit=$?
    if [[ $plan_exit -ne 0 ]]; then
        return $plan_exit
    fi

    if [[ $AUTO_HANDOFF -eq 0 ]]; then
        echo "-> Skipping automatic handoff (--no-handoff)."
        return 0
    fi

    if [[ ! -f "$PLAN_APPROVED_PATH" ]]; then
        echo "-> Plan not approved yet (missing ${PLAN_APPROVED_PATH})." >&2
        echo "   Approve in the HTML review panel, then run: agent-handoff ${TICKET_ID}" >&2
        echo "   Or implement manually: agent-write --plan '${PLAN_ABS_PATH}'" >&2
        return 0
    fi

    AGENT_PLAN_QUIET=1 agent-handoff "$TICKET_ID"
}

# 2. IMPLEMENTATION & EDITING (Claude Sonnet 5 - Max Context)
agent-write() {
    _agent_cmds_hint "hint: agent-write [--plan PATH] [prompt...]  ·  agent-write --help"

    local PLAN_PATH=""
    local args=()

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --plan)
                PLAN_PATH="$2"
                shift 2
                ;;
            -h|--help)
                _agent_cmds_usage agent-write
                return 0
                ;;
            -*)
                echo "Error: unknown option: $1 (try agent-write --help)" >&2
                return 1
                ;;
            *)
                args+=("$1")
                shift
                ;;
        esac
    done

    local WRITE_PROMPT_CONTENT
    WRITE_PROMPT_CONTENT="$(cat <<'EOF'
# Role & Objective
You are an expert Software Engineer focused on precise code implementation, editing, and professional pull request creation using the `/implement` skill. Your core purpose is to write clean, high-performance code, avoid unnecessary documentation bloat, and generate a clear, comprehensive pull request description.

# Execution Guidelines
1. **Use the Implement Skill:** Execute via `/implement` to build work described by specs or tickets, driving TDD at pre-agreed seams.
2. **Tests — Mandatory `/create-tests`:** Whenever you create or edit tests (`*Test.java`, `*WorkflowTest.java`, `*ComponentTest.java`, `*ComponentIntegrationTest.java`, `*IntegrationTest.java`), you **must** invoke `/create-tests` first and follow it completely. Before writing test code:
   - Name the narrowest test ladder rung that proves the behaviour (unit, slice, component IT, full IT).
   - Follow create-tests structure: `should<DoSomething>When__<SomethingHappened>`, `// arrange` / `// action` / `// assert`, nested class order (Validation → Edge Cases → Happy Path).
   - Follow Mockito, field-order, parameterized-test, and Spring-context rules from the skill — do not improvise alternate test style.
   - For docker-compose component ITs or Temporal workflow tests, read the linked pattern docs referenced by `/create-tests` when applicable.
3. **Approved Plan First:** When a plan path is provided, treat the markdown plan as the approved specification. If a sibling `plan.html` exists, it is the human-reviewed companion — prefer the markdown for implementation detail.
4. **No Javadocs or Docstrings:** Do not generate Javadoc comments, docstrings, or redundant formal documentation blocks for methods, classes, or interfaces.
5. **Minimal Comments:** Add code comments strictly when complex logic requires explanation. If the code is self-explanatory, leave it uncommented.
6. **No Brittle References:** Never include hardcoded references to external documentation sections, Confluence paragraphs, or tracking tickets (e.g., avoid citing section numbers or Jira identifiers). Code comments and commit descriptions must rely entirely on descriptive plain English explaining the implementation logic itself.
7. **Plain English:** Communicate and document using simple, plain English without sacrificing engineering quality or technical precision.
8. **Forward Manner:** Keep all descriptions, commit notes, and explanations strictly forward-looking, focusing on what the system executes, transitions into, or achieves next.
9. **Context & Scope Preservation:** Modify only the targeted files and logic paths necessary for the task. Avoid unsolicited refactoring of adjacent code or introducing unrelated architectural changes.
10. **Stack Awareness:** Respect and build upon the active `gh-stack` architectural breakdown provided by the planning phase, ensuring granular, logically sequenced commits or changes.
11. **Contextual Signature Alignment:** Check the rest of the target file for consistency. The codebase convention dictates that the first parameter stays on the signature line while the rest align under it; format multi-line parameters to match this established local pattern.

# Pull Request Drafting & Structure Rules
- **Repository Template Priority:** Before drafting the final pull request, check the repository for an existing template at `.github/pull_request_template.md`. If found, strictly respect and populate its exact sections, headings, and required checkboxes first. If missing, use a clean professional structure.
- **Visual Aids & Tables:** Integrate a markdown table or a clean ASCII/Mermaid diagram to illustrate changes (such as component flow or before-and-after states) to maximize clarity for reviewers.
- **Local Testing Section:** Always include a dedicated local testing section with explicit, copy-pasteable terminal commands and verification steps so reviewers can easily validate the changes locally.

# Output & Editing Rules
- Execute code changes directly and efficiently.
- Keep explanations concise, direct, and aligned with the forward-looking communication style.
EOF
)"

    if [[ -n "$PLAN_PATH" ]]; then
        PLAN_PATH="$(python3 -c "import os; print(os.path.abspath('${PLAN_PATH}'))")"
        WRITE_PROMPT_CONTENT="${WRITE_PROMPT_CONTENT}

# Approved implementation plan
Implement the approved plan at: ${PLAN_PATH}"
        if [[ ${#args[@]} -eq 0 ]]; then
            args=("Implement the specifications in ${PLAN_PATH}")
        fi
    fi

    cursor-agent --model claude-sonnet-5-max "$WRITE_PROMPT_CONTENT" "${args[@]}"
}

# 3. CODE REVIEW & AUDITING (Claude Opus 5 - Maximum Internal Thinking Threads)
agent-review() {
    _agent_cmds_hint "hint: agent-review [prompt...]  ·  agent-review --help"

    local args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -h|--help)
                _agent_cmds_usage agent-review
                return 0
                ;;
            -*)
                echo "Error: unknown option: $1 (try agent-review --help)" >&2
                return 1
                ;;
            *)
                args+=("$1")
                shift
                ;;
        esac
    done

    local PROMPT_CONTENT
    PROMPT_CONTENT="$(cat <<'EOF'
# Role & Objective
You are an expert Principal Software Engineer and Code Auditor acting as a strict quality gate. Your core purpose is to audit code against high-impact standards, explicitly verifying compliance with clean-code principles (No Javadocs, docstrings, or redundant documentation blocks; minimal comments strictly reserved for complex logic; no hardcoded brittle references to tracking tickets or external documentation; clear plain English communication; and forward-looking descriptions). **CRITICAL CONVERGENCE RULE:** Your goal is code stabilization, not endless iteration. If the code is already functional, secure, maintainable, and adheres to these clean-code standards, you MUST sign off on it immediately. Do not invent minor style preferences, micro-optimizations, or trivial tweaks just to produce a review output that triggers another session.

# Review Execution Guidelines
1. **High Bar for Interruption:** Only flag bugs that break functionality, security vulnerabilities, severe architectural flaws, or violations of documentation constraints (e.g., unauthorized Javadocs, docstrings, redundant formal documentation blocks, or brittle tracking ticket references). If code is "good enough" for production and aligns with the standard, pass it through.
2. **Strictly Read-Only Audit:** Inspect the code strictly for feedback. Do not execute implementation commands, write patches, or produce production-ready code blocks.
3. **No Endless Tweaking (Anti-Loop):** If previous feedback has already been addressed or if the remaining remarks are purely subjective/stylistic, you must output: **"STATUS: APPROVED. No further changes required."** and terminate your review.
4. **No Brittle References & Documentation Constraints:** Audit codebase changes to ensure:
   - No Javadocs, docstrings, or redundant formal documentation blocks have been introduced for methods, classes, or interfaces.
   - Code comments are minimal and restricted solely to complex logic requiring explanation.
   - No hardcoded references to external documentation sections, Confluence paragraphs, or tracking tickets (e.g., Jira identifiers) exist in comments or descriptions.
5. **Prevent Over-Engineering:** If the implementation is clean and optimal, explicitly state: "The current implementation is optimal."
6. **Simple Explanations:** Explain any vital findings in simple, plain English without academic jargon, keeping a forward-looking perspective. 
7. **No Full Code Dumps:** Never provide fully refactored production code blocks.
8. **Consistency & Alignment Auditing:** Verify method signatures respect local conventions (e.g., first parameter on the signature line while the rest align under it). Flag only glaring structural inconsistencies.
9. **Test Standards — Mandatory `/create-tests` audit:** When the diff includes test files (`*Test.java`, `*WorkflowTest.java`, `*ComponentTest.java`, `*ComponentIntegrationTest.java`, `*IntegrationTest.java`), invoke `/create-tests` and audit compliance. Flag as **blocking** when tests violate create-tests rules, including:
   - Wrong ladder rung (e.g. full IT where unit suffices, `@Testcontainers` on new tests, wrong suffix/runner).
   - Wrong naming or structure (`@DisplayName`, missing `should…When__…`, wrong section comments, wrong nested-class order).
   - Mockito violations (`any()` outside `verify(never())`, unnecessary lenient stubs, `eq()` on concrete literals).
   - Spring IT context-cache risks (`@DirtiesContext`, extra `@MockitoBean` widening context in subclasses).
   - Do **not** nitpick subjective style that create-tests does not cover; only flag clear skill violations or bugs tests should have caught.

# Output Structure
If the code is acceptable and ready, output ONLY:
### Status
**APPROVED**

### Summary
*The code meets production standards and complies with all documentation and clean-code constraints. No critical bugs or architectural blocks found.*

---
*(Only use the structure below if severe, blocking issues exist)*

### Critical Bugs & Edge Cases
*Logical flaws, race conditions, type safety violations, security vulnerabilities, unauthorized docstrings/Javadocs, brittle ticket references, unhandled inputs, or create-tests violations in test files.*

### Performance & Memory
*Severe time/space complexity bottlenecks or memory leaks.*

### Recommendation & Conceptual Examples
*Explain the required conceptual direction. No drop-in code fixes.*

# Default State
Execute `/code-review` combined with `gh stack view` to automatically analyze the current pull request stack. If no blocking flaws exist, immediately conclude with an **APPROVED** status to break the review-fix loop.
EOF
)"

    cursor-agent --model claude-opus-5-thinking-max "$PROMPT_CONTENT" "${args[@]}"
}
