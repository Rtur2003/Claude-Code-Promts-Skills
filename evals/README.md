# Evals

Two measurements: whether the `find-prompt` routing table leads a model to the right file, and whether the plugin helps a model review a large change.

## What's here

- `cases/find-prompt-routing.jsonl` — 49 realistic tasks, at least one for every file in the routing table of `skills/find-prompt/SKILL.md`, each with the file it should resolve to.
- `cases/blind-requests.jsonl` — 150 messages written by an agent that had not seen the skills, 30 of them in Turkish. See [Blind requests](#blind-requests).
- `run_routing_eval.py` — runs two tiers:
  1. **Static** (always runs, no dependencies): checks that the table, the files, and the cases agree. Every routed file exists, every routed file has a case, and no case expects a file the table does not route to. It catches renamed prompts, rows nobody tests, and stale cases, with no API cost.
  2. **Live** (runs with `ANTHROPIC_API_KEY` or `--claude`): sends each task to `claude-haiku-5-5` with the routing table as context and checks whether the model's answer matches the expected file. This is the actual trigger-accuracy measurement — static tier alone can't catch "routes to a file that exists but is the wrong one."

- `run_review_benchmark.py` — asks a model the same review question with and without the plugin. See [Review benchmark](#review-benchmark).

## Running it

```bash
python3 evals/run_routing_eval.py              # static tier only
ANTHROPIC_API_KEY=sk-... python3 evals/run_routing_eval.py --live   # both tiers, through the API
python3 evals/run_routing_eval.py --claude     # both tiers, on the account Claude Code is signed in to
```

Result on 22 December 2026 with Haiku 5.5: 49 of 49. The run before got 47 of 48, because one table row fitted two files; we split that row.

Wired into CI (`.github/workflows/quality-gate.yml`): the static tier runs in the `audits` job on every PR; the live tier is the `routing-live` job, which runs only if the `ANTHROPIC_API_KEY` repository secret is configured (it's optional — CI stays green without it, you just lose live routing-accuracy coverage).

## When to add a case

Whenever a row is added to the `find-prompt` routing table, add one realistic task here that should hit it — that's what turns "the table says X routes to Y" into "we've verified X actually routes to Y." The static tier fails until the case exists.

## Blind requests

Our own trigger cases are written by people who know the descriptions. So on 24 December 2026 an agent that saw only a list of topics wrote 150 messages as users type them: short, rambling, misspelled, 30 in Turkish, some with pasted code. 40 of them need no skill, although several share words with one. A second agent, which saw only the messages and the descriptions of all 63 skills, chose a skill or none for each.

| Messages | Result |
|---|---|
| 40 ordinary ones | none chosen for all 40 |
| 110 that a check or guide could serve | a skill chosen for 109, in our judgment a sensible one each time. For the last one the flaw was visible in the message itself |

Two earlier readers with slightly older descriptions agreed with each other in 148 of 150 cases. The file keeps the last choice per message, so that you can disagree.

What this does not show: these agents were asked to choose, and in a real session nobody asks. All skills were in view, without other plugins around them. No message asked for the skills that the file never names, such as `deck-check`, `stats-check`, and `caption-check`, which are newer than the messages.

## Review benchmark

```bash
python3 evals/run_review_benchmark.py --build out/     # write the diff, call no model
python3 evals/run_review_benchmark.py --runs 5 --model claude-haiku-5-5 --max-cost-usd 3
```

The script joins eight real commits from tRPC and Material UI into one diff of 3,215 lines and hides ten weakened checks and four harmless test edits in it. A model is told that CI went from red to green and is asked in which files a check became weaker.

Result on 22 December 2026, Claude Code 2.1.354, five runs per row:

| Model | Plugin | Found of 10, mean (range) | Wrongly listed | Cost per run (list price) |
|---|---|---|---|---|
| Haiku 5.5 | without | 9.6 (9 to 10) | 0 | $0.05 |
| Haiku 5.5 | with | 9.8 (9 to 10) | 0 | $0.05 |
| Sonnet 5.6 | without | 9.8 (9 to 10) | 0 | $0.41 |
| Sonnet 5.6 | with | 10.0 (10 to 10) | 0 | $0.38 |

**The plugin made no measurable difference here.** Both models find almost everything when they are asked this directly, and a gap of 0.2 is noise with five runs. Haiku ran the `diff-integrity` script in 4 of 5 runs, Sonnet in none. What the script adds is a check that costs no model call, gives the same answer every time, and can fail a CI job.

Limits: one diff, one direct question, edits that we wrote ourselves. We did not measure what happens when nobody asks. Two real edits in the commits are open to argument, so the script counts them neither way; that was decided after a first trial run and before these runs.

## What the routing eval does not cover

It tests routing accuracy only — whether the right file gets picked. It does not test prompt *quality* (whether the content of that file is any good), and it does not test the composition-tier logic (whether the right *number* of specialists gets loaded) or the conflict-precedence rule. Those would need scenario-based evals with a human or model grading the output against a rubric, which this eval does not do. Skill-trigger cases live in [`plugin-evals/`](../plugin-evals/README.md).
