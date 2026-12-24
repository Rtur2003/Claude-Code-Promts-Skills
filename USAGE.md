# Usage Guide

## With the plugins

Say what you want in your own words, or type the command. [Start here](docs/start-here.md) has the list by field.

| Situation | Say or type |
|---|---|
| Claude says that it is done | `/apei:prove-done` |
| The build went green after an AI change | `/apei:diff-integrity` |
| An agent suggested a package | `/apei:dependency-check npm:<name>` |
| You want a second opinion on a branch | "Use the diff-reviewer agent on this branch" |
| An agent wrote both the code and its tests | `/apei-quality:mutation-check` |
| A migration goes live tonight | `/apei-backend:migration-check` |
| A Terraform plan is too long to read | `/apei-infra:plan-risk` |
| A total in a workbook looks wrong | `/apei-office:workbook-check` |
| A reference list came from an AI | `/apei-research:reference-check` |
| You upgrade to a new Claude model | `/apei-ai:claude-api-scan` |

The rest of this page is about the prompts.

## Selection Rules

1. Load nothing for a change you can describe in one sentence.
2. Otherwise take **Agent System** plus the **one** specialist for the field.
3. Take a second only when the task spans two fields ([rules](prompts/english/workflows/prompt-selector-guide.md#composition-tiers-source-of-truth)).

## Common Scenarios

| Scenario | Prompt Setup |
|----------|--------------|
| General autonomous development | Agent System |
| Production debugging / incident | Agent System + Debugging & Troubleshooting |
| Security audit | Agent System + Security Audit |
| Code review | Agent System + Code Review |
| Architecture design | Agent System + Architecture Patterns |
| Tooling choice | Agent System + Technology Stack |
| Performance optimization | Agent System + Performance |
| Multi-agent execution / dynamic workflows | Agent System + Multi-Agent Orchestration |
| Thinking depth / effort / plan mode | Agent System + Claude Code Thinking & Planning |
| Pick a model or effort level | Model Selection Guide |
| Claude Code setup/config | Agent System + Claude Code Workflow |
| Write a Claude skill | Agent Skills |
| Connect an external system (MCP) | MCP Integration |
| Build/distribute a plugin | Claude Code Plugins |
| Automate on a lifecycle event | Hooks & Automation |
| Build an agent on the Agent SDK | Agent SDK Guide |
| Interactive app/API work | Foundation + one project-type prompt |

## Copy-Paste Setup

### Agent mode

```text
[Paste Agent System prompt]
Task: <your task>
Success criteria: <measurable outcomes>
Constraints: <scope, time, risk>
```

### Interactive mode

```text
[Paste Foundation prompt + project-type prompt]
Task: <your task>
Start with Analyze phase.
```

## Quality Gate Before Completion

- Requirements met
- Validation passed
- Risks addressed or explicitly documented

## Portfolio Governance

Use the 90-day governance process to keep the prompt set lean:
- [Portfolio Maintenance Guide](prompts/english/workflows/portfolio-maintenance-guide.md)
- [Prompt Review Checklist](prompts/english/workflows/prompt-review-checklist.md)

## Outcome-First Task Briefs

For short, high-signal task specs, use:
- [Recorded examples](prompts/english/examples/README.md)
