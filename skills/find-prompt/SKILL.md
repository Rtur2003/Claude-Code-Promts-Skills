---
name: find-prompt
description: Finds the specialist prompt or check that fits a task, loads it, and continues the work with it. Use when the user names a coding or Claude Code task ("add OAuth", "set up hooks", "review this PR", "pick a model"), asks which prompt or skill to use, or when you enter this repo and need to orient.
argument-hint: "[task; defaults to the current one]"
---

# Find the right prompt and run with it

Match the task to a file in this library, read it, and carry on with the work under it.

**First ask whether anything should be loaded.** For a typo, a rename, a question, or a change you can describe in one sentence, load nothing: say so and do it. If a check skill answers the question, run the skill and load no prompt.

## Steps

1. **Take the task** from `$ARGUMENTS`, or from the work already going on in this conversation. If it is unclear, ask one short question.
2. **Pick the row** in the table below. One specialist is the default. Take a second only when the task really covers two fields, and name the reason. For parts that should run in separate contexts, use Multi-Agent Orchestration. The [selector guide](../../prompts/english/workflows/prompt-selector-guide.md) says what wins when two prompts disagree.
3. **Read the files.** Table paths start at `${CLAUDE_SKILL_DIR}/../../prompts/english/`; the base is `agents/claude-agent-system-prompt.md` there. If `${CLAUDE_SKILL_DIR}` appears literally, it is the folder of this file. If a path does not exist, the copy is incomplete: say so (`claude plugin update`, or `git pull`) and go on without it.
4. **Continue, don't restart.** Keep every fact, decision, and limit already set in the conversation. Take from the prompt what this task needs: decisions, versions, and traps. Its phases are no form to fill in.
5. Say in one line what you loaded and why, then work.

## Routing table

Paths are relative to `prompts/english/`.

### Running Claude Code itself (base prompt not needed — the Claude Code prompt is enough alone)

| Task is about… | Load |
|---|---|
| writing / debugging a skill, `SKILL.md` | `agents/agent-skills-prompt.md` |
| connecting a DB / browser / API / tool via MCP | `agents/mcp-integration-prompt.md` |
| a plugin, a marketplace, bundling/sharing config | `agents/claude-code-plugins-prompt.md` |
| a hook, running something on edit/commit/stop, blocking a command | `agents/hooks-automation-prompt.md` |
| subagents, parallel agents, dynamic workflows, `/batch`, whole-codebase audit, writer/reviewer | `agents/multi-agent-orchestration-prompt.md` |
| CLAUDE.md, settings.json, `.claude/rules`, permissions | `agents/claude-code-workflow-prompt.md` |
| effort levels, `ultrathink`, plan mode, how much to think | `agents/claude-code-modes-prompt.md` |
| which model to use, Opus vs Sonnet vs Haiku vs Fable, pricing | `workflows/model-selection-guide.md` |
| what a current Claude Code build can do — plan mode, rewind, headless, surfaces | `workflows/claude-code-native-features-guide.md` |
| building an agent in Python/TS, the Agent SDK, `query()` | `workflows/agent-sdk-guide.md` |
| AGENTS.md, one config across Cursor/Codex/Aider, the primary source for a claim | `workflows/reference-resources.md` |
| evaluating or installing a skill, plugin, MCP server, or agent toolkit | `workflows/ecosystem-discovery-guide.md` |

### Building software (base = Agent System + the one specialist below)

| Task is about… | Specialist |
|---|---|
| web frontend — React/Vue/Angular/Svelte, a page, a component | `project-types/web-development-prompt.md` |
| building or changing a REST/GraphQL/gRPC API, an endpoint | `project-types/api-development-prompt.md` |
| designing an API contract or schema before the code — GraphQL SDL, OpenAPI | `agents/api-design-graphql-prompt.md` |
| an end-to-end app, frontend + backend together | `agents/fullstack-development-prompt.md` |
| iOS / Android / React Native / Flutter / KMP | `project-types/mobile-development-prompt.md` |
| a desktop app — Tauri / Electron / MAUI / Qt | `project-types/desktop-development-prompt.md` |
| a data pipeline — ETL, streaming, Kafka, Airflow, dbt | `agents/data-engineering-prompt.md` |
| an ML model, training, RAG, an LLM feature | `project-types/data-science-ml-prompt.md` (+ `agents/ai-llm-integration-prompt.md` for app-side integration) |
| Kubernetes, CI/CD, Terraform/OpenTofu, Docker, Cloudflare | `project-types/devops-cicd-prompt.md` (+ `agents/cloud-infrastructure-prompt.md` for multi-region / IaC depth) |
| a database schema, SQL, indexing, a slow query | `agents/database-optimization-prompt.md` (+ `project-types/database-sql-prompt.md` for data modeling) |
| a game — Unity / Unreal / Godot / Bevy, netcode | `project-types/game-development-prompt.md` |
| firmware, embedded, IoT, an MCU, an RTOS | `project-types/embedded-iot-prompt.md` |
| a smart contract, Solidity, web3, an L2 | `project-types/blockchain-web3-prompt.md` |
| anything else / language-agnostic | `project-types/general-software-development-prompt.md` |

### Improving existing code (base = Agent System + the one specialist below)

| Task is about… | Specialist |
|---|---|
| reviewing a PR or change set | `agents/code-review-prompt.md`. Also load `agents/ui-design-systems-prompt.md` if the change touches UI, or `agents/security-audit-prompt.md` if it touches auth/data. If git is available and you can see the diff, `/code-review` (the bundled skill) is an option too. |
| security — a vulnerability, threat model, auth, secrets | `agents/security-audit-prompt.md` |
| a production incident, "it's broken", root cause, a bug | `agents/debugging-troubleshooting-prompt.md` |
| reducing complexity or technical debt, cleaning up | `agents/refactoring-prompt.md` |
| adding tests, a test strategy, coverage, a flaky test | `agents/testing-strategies-prompt.md` |
| slowness — latency, throughput, cost, memory, bundle size | `agents/performance-optimization-prompt.md` |
| migrating a framework/runtime/DB, a major version bump | `agents/migration-upgrade-prompt.md` |
| logs, metrics, traces, alerting, observability | `agents/monitoring-observability-prompt.md` |
| fault tolerance — retries, circuit breakers, resilience | `agents/error-handling-resilience-prompt.md` |
| accessibility — WCAG, screen readers, a11y | `agents/accessibility-audit-prompt.md` |

### Deciding (base = Agent System + the one specialist below)

| Task is about… | Specialist |
|---|---|
| system design, an architecture pattern, trade-offs | `agents/architecture-patterns-prompt.md` |
| choosing a tool or library — "what should I use for X" | `agents/technology-stack-prompt.md` |
| GDPR / HIPAA / SOC 2 / PCI, regulated scope | `agents/compliance-governance-prompt.md` |
| branching, commits, the release process | `agents/git-version-control-prompt.md` |
| DX, linting, onboarding, the dev environment | `agents/developer-experience-tooling-prompt.md` |
| a monorepo, multi-package coordination, Turborepo/Nx | `agents/monorepo-complex-projects-prompt.md` |
| writing docs, a README, API reference | `agents/documentation-prompt.md` |
| a design system, tokens, a component library, theming | `agents/ui-design-systems-prompt.md` |
| consequential research, source verification, product/service comparison, recommendation beyond coding | `agents/evidence-driven-research-prompt.md` |

### Checking the work (skills in this plugin; no prompt to load)

| Task is about… | Use |
|---|---|
| "is it really done?", evidence before a commit or PR | the `prove-done` skill |
| a new test that should be able to fail, TDD | the `test-first` skill |
| tests or CI that went green suspiciously fast | the `diff-integrity` skill |
| a package name an AI suggested, a new dependency | the `dependency-check` skill |
| a hook, rule, or CLAUDE.md that has no effect | the `setup-audit` skill |
| ending a session with work left, or reading such a note | the `handoff` skill |
| an independent review of a finished change | the `diff-reviewer` or `security-reviewer` subagent |
| a report or article, checked against its sources | the `research-verifier` subagent |
| many findings or claims at once, with agents that check each other | the workflows `/apei:verify-findings`, `/apei:check-claims` |

### Checks for one field (separate plugins; no prompt to load)

Use the skill if it is in your list of skills. If it is not, name the plugin and its install line once, `/plugin install <plugin>@claude-code-prompts`, and carry on without it.

| Task is about… | Plugin | Skills |
|---|---|---|
| test quality, coverage of a change, flaky tests, copied code, PR text, what a package publishes | `apei-quality` | `mutation-check`, `change-coverage`, `flaky-check`, `reuse-check`, `pr-check`, `release-check` |
| a migration, an API spec change, row level security, personal data in logs | `apei-backend` | `migration-check`, `contract-diff`, `access-rules-check`, `privacy-check` |
| accessibility, contrast, translations, a static site, interface design | `apei-web` | `a11y-check`, `theme-contrast`, `locale-check`, `site-check`, `frontend-design` |
| GitHub Actions, a Terraform plan, Docker or Kubernetes files, alerts and SLOs | `apei-infra` | `workflow-audit`, `plan-risk`, `container-check`, `slo-check` |
| a notebook, a train/test split, an A/B test, a CSV file, dbt or Airflow | `apei-data` | `notebook-check`, `split-check`, `experiment-check`, `table-check`, `pipeline-check` |
| an Excel workbook, two lists that should match, a contract, a project plan, a slide deck | `apei-office` | `workbook-check`, `reconcile-lists`, `document-check`, `document-diff`, `schedule-check`, `deck-check` |
| quotes, references, stale docs, requirements, grading, statistics in a paper, subtitles, a research brief | `apei-research` | `quote-check`, `reference-check`, `doc-drift`, `spec-check`, `rubric-check`, `stats-check`, `caption-check`, `research-brief` |
| Claude API code, MCP tools, evals, CLAUDE.md rules, long runs, token cost | `apei-ai` | `claude-api-scan`, `tool-audit`, `agent-eval`, `enforce-rules`, `long-run`, `session-cost` |
| a store release, Electron or Tauri, firmware, Unity or Godot, Solidity | `apei-apps` | `mobile-release`, `desktop-check`, `firmware-check`, `game-check`, `solidity-check` |

## Rules

- The base is not needed for a task that is only about running Claude Code; that prompt is enough alone.
- If nothing matches, read `${CLAUDE_SKILL_DIR}/../../prompts/english/INDEX.md`. If that does not help either, work without a prompt.

## Limits

- **Effect not measured.** The routing is tested ([evals](../../evals/README.md)); whether a loaded prompt improves the result is not. A prompt helps most where your knowledge is old or the field has traps, and least with ordinary code in a codebase you can read.
- The version tables carry a date. For anything that costs money or cannot be undone, check the official page.

## Remember

> Load the least that changes the result. Nothing is a valid choice.
