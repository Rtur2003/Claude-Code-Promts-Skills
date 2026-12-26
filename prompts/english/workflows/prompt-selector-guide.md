# Prompt Selector Guide

> **Skill First** | **One Specialist** | **Stated Reason for More**

**Use this when:** deciding whether a task needs a skill, a prompt, both, or neither.
**Skip to:** [Packs](#skills-by-pack) · [Tiers](#composition-tiers-source-of-truth) · [Budget](#token-budget) · [Conflicts](#conflict-precedence)

This page holds the rules for combining. Which prompt belongs to which task is in one table only, in [find-prompt](../../../skills/find-prompt/SKILL.md).

## Role

You pick the least material that changes how a task turns out. Every loaded page competes with the user's own code and rules for attention.

## Protocol: PICK

```
P → PROOF    — Is there a script that answers the question? Run it
I → INTENT   — No script: which one field owns the task?
C → COMBINE  — Agent System plus that one prompt
K → KEEP OUT — Every further prompt needs a reason you can say aloud
```

## Phases

### Phase 1: Skill, prompt, or nothing

| The task | Take | Why |
|---|---|---|
| Typo, rename, a change you can describe in one sentence | Nothing | A prompt costs more than it adds |
| "Is this true / safe / complete?" | A check skill | It runs a script and gives an exit code. A prompt can only remind |
| "Build or change this" | One prompt for the field, then the check skills it names | Decisions, versions, and traps the model may not know |
| "Why does this fail?" | [`root-cause`](../../../skills/root-cause/SKILL.md) | A method, not a field |
| Work over several sessions | [`plan-work`](../../../skills/plan-work/SKILL.md), [`handoff`](../../../skills/handoff/SKILL.md) | State in a file survives a full context |

### Phase 2: Pick the pack

#### Skills by pack

`apei` is the base. Add packs for the fields you work in; `apei-all` installs everything, and its [cost per session](../../../docs/context-cost.md) is measured.

| Pack | Question it answers | Goes with these prompts |
|---|---|---|
| `apei` | Did it really work? Were tests or CI weakened? | Agent System, any |
| `apei-quality` | Would the tests notice a bug? | Testing Strategies, Code Review |
| `apei-backend` | Does the migration lock, does the API break clients, who can read the data? | API Development, Database & SQL, Security Audit |
| `apei-web` | Can everybody use the page, in every language? | Web Development, UI & Design Systems, Accessibility Audit |
| `apei-infra` | What will this pipeline or plan do? | Cloud & Infrastructure, DevOps & CI/CD, Monitoring |
| `apei-data` | Can you trust the numbers? | Data Science & ML, Data Engineering |
| `apei-office` | Do the spreadsheet, contract, and plan add up? | None needed |
| `apei-research` | Does the source say that? | Evidence-Driven Research, Documentation |
| `apei-ai` | Does your agent work, and what does it cost? | AI & LLM Integration, MCP Integration |
| `apei-apps` | Will the store, the board, the engine, or the chain refuse it? | Mobile, Desktop, Embedded, Game, Blockchain |

### Phase 3: Combine prompts

#### Composition Tiers (Source of Truth)

| Tier | Composition | When |
|---|---|---|
| **0** | Agent System alone, or the Quick Reference | No field owns the task, or it is small |
| **1** | Agent System + 1 specialist or project type | The default |
| **2** | Agent System + 2 | Two fields, and each adds decisions the other lacks: an API contract **and** its access rules |
| **3** | Agent System + Multi-Agent Orchestration | Independent parts, or a review that must not see the author's reasoning |

Move up when you can name what the current set does not cover. Two prompts that overlap (Security Audit with Compliance for the same login form) mean that one of them is the wrong pick.

In a chat without file access, use the [Foundation prompt](../base/claude-foundation-prompt.md) in place of the Agent System.

#### Token Budget

Measured on 24 December 2026 as file size divided by four, so treat it as an estimate:

| Tier | Prompt text |
|---|---|
| Quick Reference | about 0.5K tokens |
| 0: Agent System | about 1.1K |
| 1: with one specialist | 2K to 4K |
| 2: with two | 3K to 7K |
| 3: with Multi-Agent Orchestration | about 3.7K, plus what the subagents use in their own contexts |

A skill adds its name and description to every session and its text only when it runs.

### Phase 4: Resolve conflicts

#### Conflict Precedence

The higher line wins:

```text
1. Safety boundary              never expose secrets, no destructive step without approval
2. Security guardrail           Security Audit, Compliance & Governance
3. Explicit user constraint     said in this conversation, then CLAUDE.md
4. Task specialist              the prompt loaded for this field
5. Style and optimization       brevity, speed, convention
```

Example: the debugging prompt says to look at the environment variables, the security prompt says never to print a secret. Security wins. Check that the variable exists and how long it is, without its value, and say in the answer which rule decided.

## Remember

> **If a script can answer it, run the script. If not, load one prompt. Load a second only with a reason.**
