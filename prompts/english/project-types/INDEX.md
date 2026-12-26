# Project-type prompts

One file per kind of project. Each holds the decisions with a default, a version table with the date it was checked (24 December 2026), commands that run without a screen, the traps that fail without a message, and the check skill that does the mechanical part.

Load the one that matches the project, together with the [Agent System prompt](../agents/claude-agent-system-prompt.md) for autonomous work or the [Foundation prompt](../base/claude-foundation-prompt.md) for a conversation. With the plugin installed, `/apei:find-prompt <task>` does this for you.

| Project | Prompt | What is worth knowing now | Skill pack |
|---|---|---|---|
| Web frontend | [Web](web-development-prompt.md) | Vitest 5 defaults, TypeScript 7 gaps, accessibility dates | `apei-web` |
| REST, GraphQL, gRPC API | [API](api-development-prompt.md) | Retries and idempotency, Hono 5, Prisma 8 | `apei-backend` |
| iOS, Android, React Native, Flutter | [Mobile](mobile-development-prompt.md) | Store dates to August 2027, AGP 9 | `apei-apps` |
| Desktop: Tauri, Electron, Qt, MAUI | [Desktop](desktop-development-prompt.md) | Electron 45 preload changes, signing rules | `apei-apps` |
| Data analysis, machine learning, LLM features | [Data and ML](data-science-ml-prompt.md) | pandas 3, scikit-learn 1.10, leakage | `apei-data`, `apei-ai` |
| CI/CD, containers, Kubernetes, Terraform | [DevOps](devops-cicd-prompt.md) | `pull_request_target` block, OIDC subjects | `apei-infra` |
| Schema design and SQL | [Database](database-sql-prompt.md) | PostgreSQL 19, live migrations, row level security | `apei-backend` |
| Games: Unity, Unreal, Godot, Bevy | [Game](game-development-prompt.md) | Headless tests per engine, Unity 6.7 | `apei-apps` |
| Firmware and IoT | [Embedded](embedded-iot-prompt.md) | Updates with rollback, Cyber Resilience Act | `apei-apps` |
| Smart contracts | [Blockchain](blockchain-web3-prompt.md) | Solidity 0.9, Glamsterdam gas changes | `apei-apps` |
| Everything else | [General](general-software-development-prompt.md) | Language baselines, test commands per ecosystem | `apei`, `apei-quality` |

## Combining

Take one project type. Add a second only when the task changes both sides, for example web and API for one feature. See the [selector guide](../workflows/prompt-selector-guide.md#composition-tiers-source-of-truth) for how much context each step costs.

## Keeping it current

Version tables age fast. When a table is older than three months, treat it as a hint and ask the registry: `npm view <package> version`, `https://pypi.org/pypi/<package>/json`, or `git ls-remote --tags <repository>`.
