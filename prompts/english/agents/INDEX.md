# Agent Prompts Index

> 34 active prompts: 9 for operating Claude Code, 25 for engineering work.

Load one that fits the task. Two only when the task really covers two fields. For work that should run in separate contexts, use [Multi-Agent Orchestration](multi-agent-orchestration-prompt.md). Tiers and what wins in a conflict: [prompt selector guide](../workflows/prompt-selector-guide.md). In Claude Code, `/apei:find-prompt <task>` picks and loads for you.

Tokens are characters divided by four, rounded to hundreds, counted on 24 December 2026.

## Claude Code operation

| Prompt | Use when | Not when | ~Tokens |
|---|---|---|---:|
| [Agent System](claude-agent-system-prompt.md) ⭐ | Any autonomous task | A small, clear change | 1,100 |
| [Quick Reference](agent-quick-reference.md) | The same rules in the fewest tokens | The full rules are loaded | 500 |
| [Agent Skills](agent-skills-prompt.md) | Writing or repairing a skill | You only want to use one | 2,100 |
| [MCP Integration](mcp-integration-prompt.md) | Connecting an external system | A CLI already does it | 2,100 |
| [Claude Code Plugins](claude-code-plugins-prompt.md) | Packaging skills, agents, hooks, workflows, mods | One project needs it | 2,400 |
| [Multi-Agent Orchestration](multi-agent-orchestration-prompt.md) | Work that splits, large audits, fresh reviewers | One line of work | 2,600 |
| [Hooks & Automation](hooks-automation-prompt.md) | Something must always or never happen | Advice is enough | 2,400 |
| [Claude Code Workflow](claude-code-workflow-prompt.md) | CLAUDE.md, rules, settings, permissions | The setup is done | 1,900 |
| [Claude Code Thinking & Planning](claude-code-modes-prompt.md) | Plan mode, effort, permission mode, interrupting |  | 1,100 |

Guides next to these: [model and effort](../workflows/model-selection-guide.md), [native features](../workflows/claude-code-native-features-guide.md), [project setup](../workflows/claude-code-setup-guide.md), [Agent SDK](../workflows/agent-sdk-guide.md).

## Engineering

| Prompt | Use when | Not when | ~Tokens |
|---|---|---|---:|
| [Code Review](code-review-prompt.md) | Reviewing a pull request or diff | You write the feature | 1,400 |
| [Security Audit](security-audit-prompt.md) | Looking for or closing vulnerabilities | Compliance paperwork | 2,600 |
| [Debugging & Troubleshooting](debugging-troubleshooting-prompt.md) | Incident, or a bug that resists the first fix | New design | 1,700 |
| [Testing Strategies](testing-strategies-prompt.md) | Test setup, legacy code, weak or flaky suites |  | 2,100 |
| [Refactoring](refactoring-prompt.md) | Changing structure, not behavior | During an incident | 1,400 |
| [Performance](performance-optimization-prompt.md) | Too slow, too expensive, out of capacity | Wrong results | 1,800 |
| [Error Handling & Resilience](error-handling-resilience-prompt.md) | Timeouts, retries, swallowed errors, outages of others |  | 2,400 |
| [Git & Version Control](git-version-control-prompt.md) | Branching, commits, untangling, undoing |  | 1,500 |
| [Documentation](documentation-prompt.md) | README, guides, reference, runbooks | Checking links only: `doc-link-audit` | 1,300 |
| [Developer Experience & Tooling](developer-experience-tooling-prompt.md) | Setup, linters, hooks, CI speed |  | 1,700 |
| [Migration & Upgrade](migration-upgrade-prompt.md) | Major versions, replacing a tool | Greenfield | 1,600 |
| [Monorepo & Complex Projects](monorepo-complex-projects-prompt.md) | Several packages, cross-package change | One small repository | 1,900 |
| [Architecture Patterns](architecture-patterns-prompt.md) | Boundaries, consistency, hard-to-undo decisions | A local fix | 1,800 |
| [Technology Stack](technology-stack-prompt.md) ⭐ | Choosing a library or tool, checking versions | The stack is fixed | 2,100 |
| [Full-Stack Development](fullstack-development-prompt.md) | A web app from table to page | One layer only | 1,700 |
| [API Design & GraphQL](api-design-graphql-prompt.md) | REST, GraphQL, RPC contracts |  | 2,000 |
| [Database Design & Optimization](database-optimization-prompt.md) | Schema, slow queries, migrations |  | 2,300 |
| [Data Engineering](data-engineering-prompt.md) | Pipelines, streams, wrong numbers | App CRUD | 2,100 |
| [AI & LLM Integration](ai-llm-integration-prompt.md) | Features on a model, RAG, agents | Using Claude Code itself | 3,000 |
| [UI/UX & Design Systems](ui-design-systems-prompt.md) | Tokens, components, themes | One screen: `frontend-design` | 2,000 |
| [Accessibility Audit](accessibility-audit-prompt.md) | WCAG 2.2, keyboard, screen reader |  | 2,000 |
| [Cloud & Infrastructure](cloud-infrastructure-prompt.md) | Terraform, Kubernetes, recovery, cost |  | 2,700 |
| [Monitoring & Observability](monitoring-observability-prompt.md) | Logs, metrics, traces, SLOs, alerts |  | 2,000 |
| [Compliance & Governance](compliance-governance-prompt.md) | GDPR, HIPAA, SOC 2, PCI, AI Act |  | 2,700 |
| [Evidence-Driven Research](evidence-driven-research-prompt.md) | Comparisons and claims with consequences | One official page answers it | 900 |

Most of these name the check skill that does the mechanical part. If the skill alone answers the question, use only the skill.

## Retired

What replaced five retired prompts: [archive](archive/INDEX.md).
