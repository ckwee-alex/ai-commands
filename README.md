# AI commands

Plan and implement with Claude Code, then review with Codex.

## Repository layout

```text
ai-commands/
├── README.md                         Repository layout, setup, and tests
├── AGENTS.md                         Rules for agents that work on this repository
├── CLAUDE.md                         Loads AGENTS.md in Claude Code
├── claude-commands/                  Shell commands for Claude Code
│   ├── claude-commands.zsh           Defines claude-plan, claude-write, and related commands
│   ├── claude_runner.py              Reads options and starts a Claude Code session
│   └── test_claude_runner.py         Tests the Claude Code runner
└── workflow/                         Plans, prompts, and reports
    ├── plan_workflow.py               Runs plan and write phases and starts Orca handoff
    ├── process_io.py                  Runs child processes and manages their input and output
    ├── plan_store.py                 Resolves ticket IDs and stores plan metadata and progress
    ├── prompt_render.py              Loads prompts and formats the task context
    ├── system-prompts/               Instructions for planning and implementation
    ├── plans/<TICKET>/               Local plan, approval marker, and logs (ignored by Git)
    ├── automation-prompts/           Instructions for session cleanup and the Confluence digest
    ├── render_digest.py              Builds an HTML digest from Markdown
    ├── markdown_render.py            Converts Markdown to HTML for the digest
    ├── report-style.css              Styles the plans and digest
    └── test_*.py, testing.py         Workflow tests and test setup
```

When you run `claude-plan`, the shell wrapper starts the runner. The runner uses the ticket ID to get the plan paths from the plan store. It then sends the planning prompt to Claude Code. After approval, the workflow can start `claude-write` in Orca.

See the [Claude commands](claude-commands/README.md) for command options and the [workflow guide](workflow/README.md) for plan files and automations.

## What Git tracks

Track source code, tests, documentation, and the prompts and stylesheet that the workflow uses. Keep files that a command writes for one run or ticket out of Git.

| Keep out of Git | Reason |
|---|---|
| `workflow/plans/` | Holds local ticket plans, approval markers, metadata, and implementation logs. |
| `logs/` directories, `*.log`, and `.approved` files | A command can write logs or approval markers outside the default plan store. |
| `__pycache__/` and `*.pyc` | Python can create these files again. |
| `.idea/` and `.DS_Store` | Hold local editor and Finder settings. |
| `pi-commands/models.env` | Older checkouts can still have this local configuration file. |

Use `git check-ignore -v <path>` to see which rule applies. See [`.gitignore`](.gitignore) for the rules.

## Setup

Install Python 3.15 and check the version.

```zsh
brew install python@3.15
python3.15 --version
```

Add this line to `~/.zshrc`.

```zsh
[[ -f "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh" ]] && source "$HOME/Documents/ai-commands/claude-commands/claude-commands.zsh"
```

If you upgrade an existing installation, remove the old `agent-commands` and `pi-commands` source lines. Open a new shell and run `claude-plan --help`. Setup is complete when the command shows its options. Claude sessions use the Claude Enterprise login.

## Review with Codex

From the repository you want to review, run Codex with GPT-6.2 Sol at max reasoning effort. Use `--uncommitted` for local changes or `--base main` to compare against a base branch.

```zsh
codex exec review -m gpt-6.2-sol -c 'model_reasoning_effort="max"' --uncommitted
```

For a review against an approved plan, give Codex the plan path and diff scope in a custom prompt.

```zsh
plan="${AI_WORKFLOW_HOME:-$HOME/Documents/ai-commands/workflow}/plans/LOAN-12345/plan.md"
codex exec review -m gpt-6.2-sol -c 'model_reasoning_effort="max"' \
  "Review the current branch against main and verify the changes against the approved plan at $plan."
```

## Tests

The tests run offline.

```zsh
python3.15 -m unittest discover -s claude-commands
python3.15 -m unittest discover -s workflow
```
