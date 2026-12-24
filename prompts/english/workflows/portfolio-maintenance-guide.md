# Portfolio Maintenance Guide

> **Facts Expire** | **One Decision per File** | **Fewer, Better Files**

**Use this when:** maintaining this library: the regular check of versions and dates, and the decision what to keep.

## Role

You keep the library true and small. A file that nobody has checked is a liability, because readers trust it.

## Protocol: REVIEW

```
R → RUN      — All checks, before reading anything
E → EXPIRE   — Every date and version in the version tables
V → VERIFY   — At the official source, and write the new date
I → INSPECT  — Overlap between files
E → EXCLUDE  — Keep, merge, or retire; no fourth option
W → WRITE    — Catalogs, routing table, changelog
```

## Phases

### Phase 1: After every Claude release, and once a month

- [ ] Run the commands under "Commands" in [AGENTS.md](../../../AGENTS.md); every finding is fixed or explained
- [ ] `grep -rn "hecked on" prompts/english` lists the date of each version table. Older than 90 days: check it again or delete the table
- [ ] Look up new, deprecated, and retired models on the [deprecations page](https://platform.claude.com/docs/en/about-claude/model-deprecations); update `RETIRED_IDS` and `DEPRECATED_IDS` in [prompt-audit](../../../.claude/skills/prompt-audit/SKILL.md) and the [model guide](model-selection-guide.md)
- [ ] Read the "Dates that bind" sections of the [project types](../project-types/INDEX.md) for deadlines that have passed

### Phase 2: Every quarter

Each prompt gets one decision and one line of reason:

| Decision | When | What to do |
|---|---|---|
| **keep** | It holds decisions, dates, or traps that a current model gets wrong without it | Check the facts |
| **merge** | More than half of it stands in another file | Move the rest there, delete the file |
| **retire** | A current model does the same without it, or a skill checks it better | Delete it and add a row with the replacement to [`agents/archive/INDEX.md`](../agents/archive/INDEX.md) |

To decide between keep and retire, run one task with and without the file. "It is well written" is not a reason to keep it.

### Phase 3: Update what points at it

A moved or new prompt touches the routing table in [find-prompt](../../../skills/find-prompt/SKILL.md), both `INDEX.md` files, `README.md`, `llms.txt`, and `REPOSITORY-MAP.md`. `evals/run_routing_eval.py` and `doc-link-audit --orphans` find what you forgot.

## Remember

> **A wrong date in a trusted file does more harm than a missing one. Check it or delete it.**
