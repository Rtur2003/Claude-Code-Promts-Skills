# Repository Map

30-second orientation. Resolve your task to one file, open it, act. Do not read the whole repo.

**Running Claude Code in this repo?** Invoke `/find-prompt <your task>` — it routes any task to the exact prompt(s) to load, in one step. As an installed plugin it is `/apei:find-prompt`.

## What this repo is

A Claude Code plugin named `apei` with two parts: tested scripts that check AI-written work (skills, hooks, review agents), and a prompt library in pure Markdown. English only. Built on the APEI cycle (Analyze -> Plan -> Execute -> Iterate). Every prompt follows `## Role` -> `## Protocol` -> `## Phases` -> `## Remember` and ends every recommendation with a concrete decision, tool, or check.

## Fast lookup

| I need... | Open |
|---|---|
| Proof that work is done | `skills/prove-done/` |
| To know whether tests or CI were weakened | `skills/diff-integrity/` |
| To check a package an AI suggested | `skills/dependency-check/` |
| To find out why a hook or CLAUDE.md has no effect | `skills/setup-audit/` |
| A pre-commit scan for credentials and leftovers | `skills/deterministic-checks/` |
| To plan a change, or find the cause of a bug | `skills/plan-work/`, `skills/root-cause/` |
| To show that a new test can fail | `skills/test-first/` |
| To pass work to another session | `skills/handoff/` |
| An independent review | `agents/`: `diff-reviewer`, `claim-verifier`, `security-reviewer` |
| The default operational prompt | `prompts/english/agents/claude-agent-system-prompt.md` |
| To route any task to the right prompt | `prompts/english/INDEX.md` |
| To pick a Claude model / effort level | `prompts/english/workflows/model-selection-guide.md` |
| To know what current Claude Code can do | `prompts/english/workflows/claude-code-native-features-guide.md` |
| To write a skill / set up MCP / build a plugin / write hooks | `prompts/english/agents/` (`agent-skills`, `mcp-integration`, `claude-code-plugins`, `hooks-automation`) |
| To run parallel agents or a dynamic workflow | `prompts/english/agents/multi-agent-orchestration-prompt.md` |
| To build a specific kind of app | `prompts/english/project-types/` |
| To improve existing code (review, debug, refactor, test, perf) | `prompts/english/agents/` specialist prompts |
| Composition examples | `prompts/english/examples/` |
| The Anthropic docs/blog sources + AGENTS.md interop + tool comparison | `prompts/english/workflows/reference-resources.md` |
| Evidence-driven research beyond coding | `prompts/english/agents/evidence-driven-research-prompt.md` |
| Skill/plugin/MCP discovery and pre-install review | `prompts/english/workflows/ecosystem-discovery-guide.md` + `skills/capability-audit/` |
| Governance / contribution rules | `CONTRIBUTING.md`, `prompts/english/workflows/prompt-review-checklist.md` |

## Directory layout

| Path | Contents |
|---|---|
| `README.md` | What the plugin does, installation, full catalog |
| `prompts/english/INDEX.md` | Global task -> file router |
| `prompts/english/agents/` | 38 active prompts: the Agent System, Claude Code operation prompts, evidence-driven research, and development specialists |
| `prompts/english/agents/INDEX.md` | Agent catalog with token counts and a task router |
| `prompts/english/agents/archive/` | Archived prompts + merge rationale |
| `prompts/english/base/` | Foundation prompt (universal best practices) |
| `prompts/english/project-types/` | 11 domain prompts (web, API, mobile, desktop, data/ML, DevOps, DB, game, embedded, blockchain, general) |
| `prompts/english/examples/` | Real usage walkthroughs |
| `prompts/english/workflows/` | Model selection, native features, Agent SDK, APEI, setup, selection, troubleshooting, maintenance |
| `prompts/english/workflows/INDEX.md` | Workflow guide catalog |
| `llms.txt` | Full LLM router index |
| `CHANGELOG.md` | Version history |
| `AGENTS.md` | Project memory for anyone working on this repo; `CLAUDE.md` imports it |
| `SECURITY.md` | Hook limits, network use, reporting |
| `.claude-plugin/` | Plugin manifest and marketplace catalog |
| `action.yml` | GitHub Action that runs `diff-integrity` and `dependency-check` on a pull request |
| `hooks/` | `hooks.json` and three scripts: irreversible commands, credential writes, and the optional proof gate. The rules are in `hooks/scripts/lib/*.awk` |
| `skills/` | 14 skills: the nine above plus `find-prompt`, `capability-audit`, `skill-audit`, `changelog-from-commits`, and `doc-link-audit` |
| `.claude/skills/` | `prompt-audit`, a skill for contributors to this library; it is not part of the plugin |
| `agents/` | Three read-only review agents |
| `shared/`, `tools/` | Code that several scripts import, and the tool that copies it into each skill folder |
| `tests/` | Tests for every script and hook, and for the consistency of these catalogs |
| `evals/` | Routing-accuracy tests for `find-prompt` — 49 cases, static + live tiers, run in CI — and a review benchmark with and without the plugin |
| `plugin-evals/` | Native `claude plugin eval` trigger cases; model runs are opt-in because they consume account usage |
| `.github/workflows/quality-gate.yml` | CI: tests on Linux, macOS, and Windows, plus lint, audits, plugin validation, and the repository's own Action |

## How to use the library

1. Start with **Agent System** (`prompts/english/agents/claude-agent-system-prompt.md`).
2. Add specialists by tier — 1 for a single-domain task (default), 2 only for two genuinely independent domains, Multi-Agent Orchestration for isolation/review work.
3. For Claude Code setup, add the relevant operation prompt (Skills / MCP / Hooks / Workflow).
4. Validate every output against explicit success criteria before adding more prompts.

Composition tiers + conflict precedence: `prompts/english/workflows/prompt-selector-guide.md`.
