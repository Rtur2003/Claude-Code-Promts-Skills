# Prompt Review Checklist

> **The Script Counts** | **You Judge** | **A Reason for Every Line**

For a new or changed prompt or guide. The structure itself is defined in [AGENTS.md](../../../AGENTS.md#prompt-structure-standards).

## 1. Let the scripts go first

```bash
python3 .claude/skills/prompt-audit/scripts/audit.py prompts/english/<folder>/<file>.md
python3 skills/doc-link-audit/scripts/check_links.py . --orphans --strict
python3 evals/run_routing_eval.py
npx markdownlint-cli2 "prompts/english/**/*.md"
```

They cover sections, navigation, index entries, retired models, filler phrases, links, and Markdown. Don't check these by hand.

## 2. What only a reader can judge

- [ ] **Would a current model do this without the prompt?** Delete what it would. This removes more than all other points together.
- [ ] **Every choice has a default** and says when to choose otherwise. "It depends" is not a choice.
- [ ] **Every fact that can expire** (version, price, date, limit) has a source and the date of the check.
- [ ] **Every number was measured or has a source.** Invented sample numbers are marked where they stand, not only at the top.
- [ ] **The code was run**, or the page says that it was not.
- [ ] **Commands** exist in the current version of the tool, and work without a person at the keyboard.
- [ ] **Each piece of advice ends in a decision, a tool, or a check.** Not "improve performance", but "run `EXPLAIN (ANALYZE)` and look for `loops=`".
- [ ] **It does not contradict** the Agent System prompt or a neighbor in the same field.
- [ ] **It names the check skill** that does the mechanical part.

## 3. The result

```markdown
**File:** prompts/english/…
**Decision:** keep / change / merge / archive
**Checked at the source:** … (date)
**Not checked:** …
**Compared with and without on:** <task, result>, or "not done"
```
