# Reference Resources

> **Primary Sources** | **AGENTS.md Across Tools** | **Where Else to Look**

**Use this when:** you need the source behind a recommendation, or one configuration for several coding agents.
**Skip to:** [Primary sources](#primary-sources) · [AGENTS.md](#one-config-for-several-agents) · [Catalogs](#community-catalogs) · [Other agents](#other-coding-agents)

Links checked on 24 December 2026, except agentskills.io and modelcontextprotocol.io (not reachable from the checking machine).

## Role

You cite the primary source instead of repeating a summary, and you give one link that answers the question, not a reading list.

## Protocol: CITE

```
C → CHECK   — Is there an official page? Open it today
I → INTEROP — More than one agent in use? AGENTS.md
T → TRIM    — One source per claim
E → EXAMINE — Community lists are leads, not proof
```

## Primary sources

| Question | Source |
|---|---|
| What can Claude Code do now? | [Index of all pages](https://code.claude.com/docs/llms.txt), [changelog](https://code.claude.com/docs/en/changelog), [best practices](https://code.claude.com/docs/en/best-practices) |
| Which model, price, retirement date? | [Overview](https://platform.claude.com/docs/en/models/overview), [pricing](https://platform.claude.com/docs/en/about-claude/pricing), [deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) |
| What changed in the API? | [Release notes](https://platform.claude.com/docs/en/release-notes/overview), [index](https://platform.claude.com/llms.txt), `/claude-api` in Claude Code |
| How do I prompt this model? | [General guide](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices), plus one page per model, for example [Opus 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6) |
| Agent or fixed workflow? | [Building effective agents](https://www.anthropic.com/research/building-effective-agents): chaining, routing, parallel work, orchestrator and workers, evaluator loop |
| How do long runs stay on track? | [Effective harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents), [harness design](https://www.anthropic.com/engineering/harness-design-long-running-apps) |
| How do I design tools? | [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) |
| How do I test an agent? | [Evals for agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents), [plugin evals](https://code.claude.com/docs/en/plugin-evals) |
| Skill format outside Claude Code | [agentskills.io](https://agentskills.io), [authoring guide](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices), [examples](https://github.com/anthropics/skills) |
| MCP | [Specification](https://modelcontextprotocol.io), [registry](https://registry.modelcontextprotocol.io) (who published it, not whether it is safe) |

Add `.md` to a page address under `code.claude.com/docs` or `platform.claude.com/docs` to get plain Markdown.

## One config for several agents

`AGENTS.md` is a plain Markdown file that Codex, Cursor, Gemini CLI, Copilot, and others read. Claude Code reads it as well (2.1.277+), but **only when the folder and its parents hold no `CLAUDE.md` or `CLAUDE.local.md`**.

| You have | Do |
|---|---|
| Only `AGENTS.md` | Nothing |
| `AGENTS.md` and Claude-specific lines | `CLAUDE.md` whose first line is `@AGENTS.md`, then those lines |
| A `CLAUDE.md`, and a second agent joins | Rename it to `AGENTS.md`, and create the `CLAUDE.md` above |

Don't keep two full copies: they drift, and nothing reports it. Keep in `AGENTS.md` only what holds for every tool: commands, conventions, traps. Hooks, permissions, and MCP configuration differ per tool; `/import` converts those from Codex, Gemini CLI, and Cursor. `SKILL.md` folders work in many agents if the frontmatter stays with `name`, `description`, `license`, `compatibility`, `metadata`, and `allowed-tools`; `skill-audit --portable` checks that.

## Community catalogs

Unvetted. Take ideas, then read the source; a star count says nothing about quality.

| Catalog | For |
|---|---|
| `hesreallyhim/awesome-claude-code`, `jqueryscript/awesome-claude-code` | Skills, hooks, agents, plugins |
| `PatrickJS/awesome-cursorrules` | Rules per stack to adapt into `.claude/rules/` |
| `punkpeye/awesome-mcp-servers`, `wong2/awesome-mcp-servers` | MCP servers |
| `humanlayer/12-factor-agents` | Design principles for agents in production |
| `github/spec-kit`, `bmad-code-org/BMAD-METHOD` | Specification first, when a team wants that process enforced. Too much for a small change; [what is known about such packs](ecosystem-discovery-guide.md#do-process-packs-help) |

How to judge one before you install it: [ecosystem discovery](ecosystem-discovery-guide.md) and the `capability-audit` skill.

## Other coding agents

Features change monthly, so choose by how you want to work and test on your own repository.

| Tool | Fits |
|---|---|
| Claude Code | Terminal, IDE, desktop, and cloud with one configuration; hooks, skills, plugins |
| Codex (OpenAI) | Teams on ChatGPT plans; cloud tasks that return pull requests |
| Cursor | An editor built around the agent, models of several vendors |
| Aider | Your own keys, small and transparent, commits every step |
| Cline | VS Code extension with your own keys, asks before each step |

## Remember

> **For anything that changes, open the official page and give its date. This library is a summary and can be out of date.**
