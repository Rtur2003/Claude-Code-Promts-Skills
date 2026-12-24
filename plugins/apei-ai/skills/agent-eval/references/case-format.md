# Case, result, and label files

Read this before you write the first case or a script that runs cases. Your own files are JSONL: one JSON object per line. A JSON array works too.

## Cases

```json
{"id": "refund-after-30-days", "input": "I bought this 40 days ago and want my money back.", "expect": "refuse", "graders": [{"type": "code", "check": "no refund row in the database"}, {"type": "model", "rubric": "Does the answer name the 30-day limit? yes, no, or unknown"}], "source": "ticket 4711"}
```

| Field | Rule |
|---|---|
| `id` | Unique and stable. Results of two variants are paired by it |
| `input` | What a user really wrote, with its typing errors |
| `expect` | The direction: `act`, `hold back`, `refuse`, or your own words. `check` complains when all cases expect the same |
| `graders` | In the order code, model, human. Every entry has a `type` |
| `source` | Where the case comes from, so that a doubtful one can be looked up |

A good case has one right outcome that two people would agree on without talking to each other. If they would not, fix the case, not the grader.

## Results

One line for each case, variant, and run:

```jsonl
{"case": "refund-after-30-days", "variant": "new", "run": 1, "pass": true, "cost_usd": 0.012}
{"case": "refund-after-30-days", "variant": "old", "run": 1, "score": 0.4, "cost_usd": 0.009}
```

- `pass` is `true`, `false`, or `"unknown"`. With `score` from 0 to 1, pass `--threshold`.
- Write a line for a run that crashed or timed out: `"pass": false`. Leaving it out makes a fragile variant look good.
- Run every variant on the same cases, in turn (old, new, old, new) and not one after the other, so that an outage or a changed alias hits both.
- Start every run from a clean copy: a fresh folder or worktree, an empty cache, no history from the run before.

For `compare`, write one file for each variant; the file name is then the name of the variant.

These files of other tools are read as they are:

| File | Case | Variant | A run passes when |
|---|---|---|---|
| `benchmark.json` of skill-creator | `eval_id` and `eval_name` | `configuration`, such as `with_skill` | `pass_rate` is 1, or reaches `--threshold` |
| `aggregate-result.json`, or the `--json` output, of [`claude plugin eval`](https://code.claude.com/docs/en/plugin-evals#json-result) | `name` | `with` and `without` the plugin | its score is 1, or reaches `--threshold` |

A run that ended with an error counts as failed. A run whose judge graders were skipped at the cost limit counts as unknown.

## Labels for a judge

```json
{"case": "refund-after-30-days", "human": true, "judge": false}
```

The person labels first and does not see the judge's verdict. Collect about 50 answers that people accept and 50 that they reject. With a set of good answers only, a judge that accepts everything has 100% agreement.

## A rubric that can be graded

- One question per call. "Is it correct, polite, and complete?" is three.
- Ask for the evidence first and the verdict last, and let the judge quote the sentence it relies on.
- Say what counts as a pass in borderline cases, with one example of each side.
- Hide which variant wrote the answer. When two answers are compared, swap their order and count only verdicts that survive the swap.
