# Quick Start

## With the plugin

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Say or type | What happens |
|---|---|
| `/apei:setup-audit` | Finds what in your current Claude Code setup silently does nothing. A good first run |
| `/apei:find-prompt <task>` | Loads the right prompt and continues the task |
| `/apei:prove-done` | Runs the project's checks and reports real exit codes |
| `/apei:diff-integrity` | Shows whether tests or CI were weakened to make a change pass |
| "Use the diff-reviewer agent on this branch" | Reviews the change with a fresh context |

The packs for single fields (web, data, Excel, research, and more) are in [Start here](docs/start-here.md).

The rest of this page is for using the prompts by hand, in any tool.

## Start Rule (Do This First)

**Agent System plus one specialist for the field of the task. For a change you can describe in one sentence, load nothing.**

The [agent index](prompts/english/agents/INDEX.md) says for each prompt when to use it and when not.

---

## 30-Second Copy-Paste Start

### Autonomous Agent Tasks

```text
[Paste Agent System prompt]
Task: <what you need done>
Success criteria: <measurable outcomes>
Constraints: <scope/risk/time>
```

### Interactive Session Tasks

```text
[Paste Foundation prompt + one project-type prompt]
Task: <what you need done>
Start with Analyze.
```

---

## 1) Base Setup

| Situation | Prompt Setup |
|-----------|--------------|
| Any autonomous coding task | **Agent System** ⭐ |
| Tight token budget | **Quick Reference** |
| Claude Code setup (CLAUDE.md, permissions) | Agent System + **Claude Code Workflow** |
| Write a skill / set up MCP / build a plugin / write hooks | **Agent Skills** / **MCP Integration** / **Claude Code Plugins** / **Hooks & Automation** |
| Pick a model or effort level | **Model Selection Guide** |
| Production debugging | Agent System + **Debugging & Troubleshooting** |
| Security-sensitive task | Agent System + **Security Audit** |

The rules for combining prompts are in the [selector guide](prompts/english/workflows/prompt-selector-guide.md). Which prompt fits which task is in the [prompt index](prompts/english/INDEX.md).

## 2) Add the Specialist for Your Field

One is the default. Take a second only when the task spans two fields and each adds decisions that the other lacks.

| Need | Add |
|------|-----|
| Architecture decisions | Architecture Patterns |
| Tool/library selection | Technology Stack |
| Multi-agent parallel flow | Multi-Agent Orchestration |
| Performance bottlenecks | Performance Optimization |
| Reliability hardening | Error Handling & Resilience |

## 3) Use APEI Loop

```text
ANALYZE → PLAN → EXECUTE → ITERATE
```

## 4) Token Budget

| Setup | About |
|--------|-------|
| Quick Reference only | 0.5K |
| Agent System | 1.1K |
| Agent System + 1 specialist | 2K to 4K |
| Agent System + 2 specialists | 3K to 7K |

Estimates: file size divided by four.

## 5) Catalogs

- [Active Agent Index](prompts/english/agents/INDEX.md)
- [Retired Prompts and Their Replacements](prompts/english/agents/archive/INDEX.md)
- [Global Prompt Index](prompts/english/INDEX.md)
- [LLM Index](llms.txt)
- [Repository Map](REPOSITORY-MAP.md)
