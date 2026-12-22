# APEI for Claude Code

**Find out whether AI-written work really holds up.**

Coding agents are good at making a build turn green. Sometimes they do it by fixing the code, and sometimes by skipping the test. This plugin gives Claude Code, and your CI, small scripts that can tell the difference, plus safety hooks, review agents, and a library of specialist prompts.

- **Runs without a model.** The checks are plain scripts with exit codes. They cost no tokens to run and give the same answer every time.
- **No dependencies.** Bash, awk, git, and the Python standard library. No `jq`, no `npm install`.
- **Tested.** Every script and hook has tests that run on Linux, macOS, and Windows in [CI](.github/workflows/quality-gate.yml).

## Install

In Claude Code 2.1.275 or later:

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
```

On an older version, add the marketplace first:

```text
/plugin marketplace add Rtur2003/Claude-Code-Promts-Skills
/plugin install apei@claude-code-prompts
```

To try it for one session without installing, clone the repository and run `claude --plugin-dir <path>`. On Windows, install [Git for Windows](https://git-scm.com/downloads/win); the hooks run in Git Bash. The scripts need Python 3.10 or newer; on Windows the command is `python`, not `python3`.

Upgrading from 2.x? The plugin was called `claude-code-prompts`, a name Claude Code now reserves. See the [changelog](CHANGELOG.md).

## See it work

An agent was asked to fix a failing payment test. The build is green again. This is what `diff-integrity` says about the diff:

```text
HIGH   .github/workflows/ci.yml:5  [unfailable-step] this step can no longer fail the build
         - run: npm test || true
HIGH   package.json:5  [lowered-threshold] lines went from 85 to 60
         "lines": 60,
HIGH   src/pay.test.ts:10  [skipped-test] a test was disabled
         it.skip('charges once', () => {
HIGH   src/pay.test.ts:11  [empty-assertion] this assertion cannot fail
         expect(true).toBe(true)
```

And `dependency-check`, on packages an agent might suggest:

```text
HIGH   npm:axois  [removed-malware] the registry replaced this package with a security placeholder
HIGH   npm:react@99.0.0  [version-not-found] version 99.0.0 was never published
HIGH   pypi:requsts  [not-found] does not exist on the registry; the name may be invented, and anyone could register it
```

And `test-first`, on a new test that passes with or without the fix it came with:

```text
with the change      exit 0  3.0s
without the change   exit 0  2.9s  (1 code file(s) as in 98ad8fa5, 1 test file(s) kept)
NOT PROVEN: the tests also pass without the change to pay.py.
```

These are real outputs, shortened, from sample projects and the live registries.

## How well it works

We froze `diff-integrity` and ran it once on projects it had not been tuned on:

- **Quiet on honest work:** 264 of 267 real commits from 11 projects, among them Express, Kafka, and scikit-learn, had no HIGH finding. Of the 3 findings, 2 were false alarms.
- **Catches planted shortcuts:** 42 of 51, of which 34 as HIGH. All 25 skipped, deleted, or always-true tests were found. It missed 9, mostly changed expected values and early returns.

The samples are small and one reader classified them. The [method, the full table, and the limits](.claude/skills/diff-integrity/SKILL.md#measured) are published with the skill.

**The right skill loads:** in 62 of 62 live sessions with Sonnet 5.6, and none loaded in 9 ordinary requests. We wrote the requests ourselves and corrected four descriptions along the way. [Cases and limits](plugin-evals/README.md#result).

**Where it made no difference:** we asked Haiku 5.5 and Sonnet 5.6 to find ten weakened checks in a 3,215-line diff, five times each with and without the plugin. Both found 9.6 to 10 on average either way. If you ask a current model directly, it finds these. The scripts are for the times nobody asks: they cost no model call and can fail a CI job. [Numbers and script](evals/README.md#review-benchmark). We have not measured whether the workflow skills and prompts make a model's work better.

## What is inside

### Evidence

Claude picks these up when they fit. You can also call them by name, for example `/apei:prove-done`.

| Skill | Answers | How |
|---|---|---|
| [`prove-done`](.claude/skills/prove-done/SKILL.md) | "Is it really done?" | Finds the project's own checks, runs them, and reports real exit codes with a fingerprint of the code they ran on |
| [`diff-integrity`](.claude/skills/diff-integrity/SKILL.md) | "Did it pass because the code is right?" | Finds skipped tests, removed assertions, silenced linters, lowered thresholds, and CI steps that cannot fail |
| [`dependency-check`](.claude/skills/dependency-check/SKILL.md) | "Does this package exist?" | Asks npm, PyPI, or crates.io, and flags typos of popular names, new packages, and install scripts |
| [`setup-audit`](.claude/skills/setup-audit/SKILL.md) | "Why does my hook or CLAUDE.md do nothing?" | Finds dead hooks, stale commands, risky permissions, literal credentials, and what your setup costs in context |
| [`deterministic-checks`](.claude/skills/deterministic-checks/SKILL.md) | "Is this safe to commit?" | Scans for credentials, conflict markers, debug leftovers, untracked TODOs, and large files |

### Workflow

| Skill | Use when |
|---|---|
| [`test-first`](.claude/skills/test-first/SKILL.md) | Adding behavior or fixing a bug. Write the test first; a script then runs it against the old code to show that it can fail |
| [`plan-work`](.claude/skills/plan-work/SKILL.md) | A change spans several files or can be read more than one way. One page, and every step names its proof |
| [`root-cause`](.claude/skills/root-cause/SKILL.md) | Something is broken, above all when one fix has already failed |
| [`handoff`](.claude/skills/handoff/SKILL.md) | Ending a session with work left. The next one can check which parts of the note are still true |
| [`find-prompt`](.claude/skills/find-prompt/SKILL.md) | You want the right specialist prompt for a task: `/apei:find-prompt add OAuth to our API` |

### Maintenance

| Skill | Use when |
|---|---|
| [`capability-audit`](.claude/skills/capability-audit/SKILL.md) | Deciding whether to install someone else's skill, plugin, or MCP server |
| [`skill-audit`](.claude/skills/skill-audit/SKILL.md) | A skill does not trigger, or two skills share a name |
| [`changelog-from-commits`](.claude/skills/changelog-from-commits/SKILL.md) | Cutting a release from Conventional Commits |
| [`doc-link-audit`](.claude/skills/doc-link-audit/SKILL.md) | Publishing Markdown docs: broken links, anchors, and orphan pages |
| [`prompt-audit`](.claude/skills/prompt-audit/SKILL.md) | Adding a prompt to this library |

### Review agents

Each one starts with a clean context, so it judges the code and not the story behind it.

| Agent | Job |
|---|---|
| [`diff-reviewer`](.claude/agents/diff-reviewer.md) | Real defects in a finished change. An empty review is a valid answer |
| [`claim-verifier`](.claude/agents/claim-verifier.md) | Tries to prove "fixed", "tested", or "handles X" false |
| [`security-reviewer`](.claude/agents/security-reviewer.md) | Traces untrusted input to its effect and reports only paths that work |

### Hooks

Installed with the plugin and active in every session:

| Hook | What it does |
|---|---|
| Irreversible commands | **Denies** recursive deletes of root, home, and system folders, and disk formatting. **Asks** before force-push, `reset --hard`, `terraform destroy`, `DROP TABLE`, `npm publish`, and similar. Reads through `sudo`, `bash -c`, `$(...)`, and PowerShell, and stays quiet for `rm -rf node_modules` |
| Credentials | Denies writing a live-looking key into a file. An edit that removes one is allowed |
| Proof gate (off by default) | If Claude finishes with code edits that no passing check covers, sends it back once to run the check or to say what is not verified. A check behind `\| tail` or `\|\| true` does not count. Turn on **Proof gate** in the plugin's options |

If the guard scripts fail to run, the call is blocked instead of let through (Claude Code 2.1.295 or later). The hooks catch accidents; they are not a sandbox. [SECURITY.md](SECURITY.md) lists their limits and everything that uses the network.

## Use it in CI, with any coding agent

The same checks run on pull requests, whoever or whatever wrote them:

```yaml
name: Diff integrity
on: pull_request
permissions:
  contents: read
jobs:
  integrity:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: Rtur2003/Claude-Code-Promts-Skills@v3.0.0
```

The job fails on a HIGH finding. If an edit is right, write the reason next to it and it moves to an "allowed" list for the reviewer: `// @ts-ignore -- integrity-allow: vendor types are wrong, see #123`.

Codex, Cursor, and other tools that read [`.agents/skills/`](.agents/skills/README.md) get the host-neutral skills from there.

## How it compares

We looked at the READMEs and file lists of six popular projects on 22 December 2026. They solve overlapping problems, and several can be installed next to this one.

| If you want | Look at |
|---|---|
| A complete development method with brainstorming, plans, and test-driven development | [obra/superpowers](https://github.com/obra/superpowers) |
| Engineering skills across the whole life cycle | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) |
| A compact set of one developer's daily skills | [mattpocock/skills](https://github.com/mattpocock/skills) |
| The largest selection of skills and agents | [affaan-m/ECC](https://github.com/affaan-m/ECC), [wshobson/agents](https://github.com/wshobson/agents) |
| Commands and personas | [SuperClaude](https://github.com/SuperClaude-Org/SuperClaude_Framework) |
| Scripted evidence about tests, packages, setup, and "done" claims | This project |

**Where they are ahead of us.** All six have far more users, so more of their rough edges have been found. Superpowers tests its skills in real agent sessions; our live evals so far check only that the [right skill loads](plugin-evals/README.md#result), not that its instructions are followed. Several come as ready packages for more coding tools. Their method skills go deeper on brainstorming, design, and front-end work, and we would rather point you there than copy them.

None of those six READMEs mentions checking a diff for weakened tests or checking for invented packages. We did not read all of their code, so tell us if we missed something. We have not compared the projects by running them side by side.

## The prompt library

38 agent prompts, 11 project-type prompts, and guides for Claude Code itself, each with a protocol, checklists, and a closing summary. They follow the **APEI** cycle: Analyze, Plan, Execute, Iterate. Nothing here is loaded until you ask for it.

Run `/apei:find-prompt <task>`, or browse the [repository map](REPOSITORY-MAP.md). To use a prompt elsewhere, paste [Agent System](prompts/english/agents/claude-agent-system-prompt.md) and one specialist; [QUICK-START.md](QUICK-START.md) shows how.

### Claude Code and models

| Topic | Prompt / Guide |
|---|---|
| Pick a model and effort level | [Model Selection Guide](prompts/english/workflows/model-selection-guide.md) |
| What a current Claude Code build can do | [Native Features Guide](prompts/english/workflows/claude-code-native-features-guide.md) |
| Write / debug Agent Skills | [Agent Skills](prompts/english/agents/agent-skills-prompt.md) |
| Connect an external system via MCP | [MCP Integration](prompts/english/agents/mcp-integration-prompt.md) |
| Bundle and distribute a plugin | [Claude Code Plugins](prompts/english/agents/claude-code-plugins-prompt.md) |
| Native subagents + dynamic workflows | [Multi-Agent Orchestration](prompts/english/agents/multi-agent-orchestration-prompt.md) |
| Automate on lifecycle events | [Hooks & Automation](prompts/english/agents/hooks-automation-prompt.md) |
| Project `.claude/` config and settings | [Claude Code Workflow](prompts/english/agents/claude-code-workflow-prompt.md) |
| Thinking depth, effort, plan mode | [Thinking & Planning](prompts/english/agents/claude-code-modes-prompt.md) |
| Build an agent programmatically | [Agent SDK Guide](prompts/english/workflows/agent-sdk-guide.md) |
| The sources behind this library + cross-tool `AGENTS.md` + adjacent agents | [Reference Resources](prompts/english/workflows/reference-resources.md) |
| Evaluate skills, plugins, MCP servers, and agent toolkits | [Capability Ecosystem Discovery](prompts/english/workflows/ecosystem-discovery-guide.md) |
| Research consequential questions beyond coding | [Evidence-Driven Research](prompts/english/agents/evidence-driven-research-prompt.md) |

### Common combinations

Start with Agent System and add one specialist. Add a second only when the task spans two independent domains; the [selector guide](prompts/english/workflows/prompt-selector-guide.md#composition-tiers-source-of-truth) has the rule.

| Task | Setup |
|---|---|
| Add a feature to a web app | Agent System + Full-Stack Development (or Web Development project type) |
| Design or change an API | Agent System + API Design & GraphQL |
| Diagnose a production incident | Agent System + Debugging & Troubleshooting |
| Security-sensitive change | Agent System + Security Audit |
| Architecture decision | Agent System + Architecture Patterns |
| Pick the stack for a new project | Agent System + Technology Stack |
| Large migration or repo-wide refactor | Agent System + Migration & Upgrade + Multi-Agent Orchestration |
| Add test coverage to legacy code | Agent System + Testing |
| Schema or query performance | Agent System + Database Design & Optimization |
| Set up Claude Code for a repo | Claude Code Workflow (+ Agent Skills / Hooks & Automation / MCP Integration as needed) |
| Build an AI feature | Agent System + AI & LLM Integration + Model Selection Guide |
| Monorepo coordination | Agent System + Monorepo & Complex Projects |

### All agent prompts

<details>
<summary>Show the full portfolio</summary>

| Prompt | Use when | Do not use when | File |
|--------|----------|-----------------|------|
| Agent System ⭐ | Any autonomous task | You only need a tiny cheat sheet | [View](prompts/english/agents/claude-agent-system-prompt.md) |
| Quick Reference | Token budget is extremely tight | You need deep specialist logic | [View](prompts/english/agents/agent-quick-reference.md) |
| Agent Skills ⭐ | Writing or debugging a Claude skill | No skill authoring involved | [View](prompts/english/agents/agent-skills-prompt.md) |
| MCP Integration ⭐ | Connecting Claude to a DB/browser/API | No external system involved | [View](prompts/english/agents/mcp-integration-prompt.md) |
| Claude Code Plugins | Packaging skills/agents/hooks to share | Nothing to distribute | [View](prompts/english/agents/claude-code-plugins-prompt.md) |
| Multi-Agent Orchestration ⭐ | Parallel agents, workflows, audits, review | Single-agent linear task | [View](prompts/english/agents/multi-agent-orchestration-prompt.md) |
| Hooks & Automation | Enforcing something on a lifecycle event | Advisory guidance is enough | [View](prompts/english/agents/hooks-automation-prompt.md) |
| Code Review | Reviewing a PR/change set | Writing new feature code from scratch | [View](prompts/english/agents/code-review-prompt.md) |
| Security Audit | Threat/risk exposure is possible | Task has no security relevance | [View](prompts/english/agents/security-audit-prompt.md) |
| Refactoring | Improving maintainability safely | Incident response under active outage | [View](prompts/english/agents/refactoring-prompt.md) |
| Testing | Building or fixing test strategy | You only need non-test docs | [View](prompts/english/agents/testing-strategies-prompt.md) |
| Documentation | Producing technical docs | You need runtime diagnosis | [View](prompts/english/agents/documentation-prompt.md) |
| Performance | Latency/throughput/cost bottlenecks | Problem is primarily correctness | [View](prompts/english/agents/performance-optimization-prompt.md) |
| Git & VCS | Workflow, branching, commit hygiene | App logic decisions | [View](prompts/english/agents/git-version-control-prompt.md) |
| Accessibility Audit | WCAG and accessibility compliance | Backend-only infrastructure change | [View](prompts/english/agents/accessibility-audit-prompt.md) |
| Migration & Upgrade | Framework/runtime/DB migrations | Greenfield implementation | [View](prompts/english/agents/migration-upgrade-prompt.md) |
| Monitoring & Observability | Logs, metrics, traces, alerts | Pure UI copy/content task | [View](prompts/english/agents/monitoring-observability-prompt.md) |
| Debugging & Troubleshooting | Root-cause and incident diagnostics | You are designing architecture from zero | [View](prompts/english/agents/debugging-troubleshooting-prompt.md) |
| Claude Code Thinking & Planning ⭐ | Effort levels and planning depth | Non-Claude environments only | [View](prompts/english/agents/claude-code-modes-prompt.md) |
| Claude Code Workflow | CLAUDE.md, rules, settings, permissions | You only need algorithm design | [View](prompts/english/agents/claude-code-workflow-prompt.md) |
| Technology Stack ⭐ | Selecting tools/libraries | Stack is fixed and approved | [View](prompts/english/agents/technology-stack-prompt.md) |
| Architecture Patterns | System design and trade-offs | Small local bug fix | [View](prompts/english/agents/architecture-patterns-prompt.md) |
| Full-Stack Development | End-to-end app delivery | Single-layer scoped work | [View](prompts/english/agents/fullstack-development-prompt.md) |
| AI & LLM Integration | RAG/agents/model integration | No AI component exists | [View](prompts/english/agents/ai-llm-integration-prompt.md) |
| API Design & GraphQL | API contract/schema design | UI-only styling task | [View](prompts/english/agents/api-design-graphql-prompt.md) |
| Cloud & Infrastructure | IaC/K8s/multi-region/cost | Local script-only changes | [View](prompts/english/agents/cloud-infrastructure-prompt.md) |
| Data Engineering | Pipelines/streaming/data quality | CRUD app without data platform scope | [View](prompts/english/agents/data-engineering-prompt.md) |
| Compliance & Governance | Regulated/security governance scope | Prototype with no compliance requirements | [View](prompts/english/agents/compliance-governance-prompt.md) |
| Monorepo & Complex Projects | Multi-package cross-cutting work | Small standalone repository | [View](prompts/english/agents/monorepo-complex-projects-prompt.md) |
| Error Handling & Resilience | Fault tolerance and degradation | Static content editing only | [View](prompts/english/agents/error-handling-resilience-prompt.md) |
| Developer Experience & Tooling | Linting/hooks/onboarding/DX | Feature logic changes only | [View](prompts/english/agents/developer-experience-tooling-prompt.md) |
| Database Design & Optimization | Schema/index/query tuning | No persistent data layer exists | [View](prompts/english/agents/database-optimization-prompt.md) |
| UI/UX & Design Systems | Design tokens/components/theming | API/backend-only task | [View](prompts/english/agents/ui-design-systems-prompt.md) |
| Evidence-Driven Research | Source-verified research, comparisons, and consequential recommendations | A primary source already answers a simple fact | [View](prompts/english/agents/evidence-driven-research-prompt.md) |

</details>

Token counts are in the [agent index](prompts/english/agents/INDEX.md). Project types (web, API, mobile, desktop, data and ML, DevOps, database, game, embedded, blockchain, general) are in the [prompt index](prompts/english/INDEX.md), and merged prompts in the [archive](prompts/english/agents/archive/INDEX.md).

## Contributing

Bug reports with a false positive or a missed case are the most useful contribution: include the exact command or diff. [CONTRIBUTING.md](CONTRIBUTING.md) covers prompts and scripts. To run the tests:

```bash
python3 -m unittest discover -s tests
```

More: [Usage scenarios](USAGE.md) · [Examples](prompts/english/examples/README.md) · [Workflow guides](prompts/english/workflows/INDEX.md) · [Routing evals](evals/README.md) · [Plugin evals](plugin-evals/README.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [llms.txt](llms.txt)

[MIT license](LICENSE)
