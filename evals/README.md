# Evals

Regression protection for the `find-prompt` routing table — evidence that the table points at real files and that a model picks the right one.

## What's here

- `cases/find-prompt-routing.jsonl` — 48 realistic tasks, at least one for every file in the routing table of `.claude/skills/find-prompt/SKILL.md`, each with the file it should resolve to.
- `run_routing_eval.py` — runs two tiers:
  1. **Static** (always runs, no dependencies): checks that the table, the files, and the cases agree. Every routed file exists, every routed file has a case, and no case expects a file the table does not route to. It catches renamed prompts, rows nobody tests, and stale cases, with no API cost.
  2. **Live** (runs only if `ANTHROPIC_API_KEY` is set): sends each task to `claude-haiku-5-5` with the routing table as context and checks whether the model's answer matches the expected file. This is the actual trigger-accuracy measurement — static tier alone can't catch "routes to a file that exists but is the wrong one."

## Running it

```bash
python3 evals/run_routing_eval.py              # static tier only
ANTHROPIC_API_KEY=sk-... python3 evals/run_routing_eval.py --live   # both tiers
```

Wired into CI (`.github/workflows/quality-gate.yml`): the static tier runs in the `audits` job on every PR; the live tier is the `routing-live` job, which runs only if the `ANTHROPIC_API_KEY` repository secret is configured (it's optional — CI stays green without it, you just lose live routing-accuracy coverage).

## When to add a case

Whenever a row is added to the `find-prompt` routing table, add one realistic task here that should hit it — that's what turns "the table says X routes to Y" into "we've verified X actually routes to Y." The static tier fails until the case exists.

## What this does not cover

This tests routing accuracy only — whether the right file gets picked. It does not test prompt *quality* (whether the content of that file is any good), and it does not test the composition-tier logic (whether the right *number* of specialists gets loaded) or the conflict-precedence rule. Those would need scenario-based evals with a human or model grading the output against a rubric, which this eval does not do. Skill-trigger cases live in [`plugin-evals/`](../plugin-evals/README.md).
