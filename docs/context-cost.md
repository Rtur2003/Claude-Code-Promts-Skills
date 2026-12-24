# What the plugins cost in every session

A plugin takes space before you use it. Claude Code puts the name and description of each skill and agent into every session, so that Claude knows what it can load ([measure plugin cost](https://code.claude.com/docs/en/plugins/measure)). The text of a skill is loaded only when the skill runs. Hooks, workflows, and the output style add nothing to this list.

<!-- context-cost:start -->

| Plugin | Skills | Agents | Characters | Tokens per session (estimate) | Budget |
|---|---|---|---|---|---|
| `apei` | 14 | 4 | 5,442 | 1,360 | 1,500 |
| `apei-ai` | 6 | 0 | 1,873 | 468 | 600 |
| `apei-apps` | 5 | 0 | 1,733 | 433 | 600 |
| `apei-backend` | 4 | 0 | 1,412 | 353 | 600 |
| `apei-data` | 5 | 0 | 1,664 | 416 | 600 |
| `apei-infra` | 4 | 0 | 1,248 | 312 | 600 |
| `apei-office` | 6 | 0 | 2,011 | 503 | 600 |
| `apei-quality` | 6 | 0 | 1,876 | 469 | 600 |
| `apei-research` | 8 | 0 | 2,369 | 592 | 600 |
| `apei-web` | 5 | 0 | 1,600 | 400 | 600 |
| **Everything (`apei-all`)** | 63 | 4 | 21,228 | 5,307 | |

All skills together take about 5,038 tokens in the skill list. That is 252% of the list of a 200,000-token model, and 50% of the list of a 1,000,000-token model.

<!-- context-cost:end -->

## Why this matters

Claude Code reserves 1% of the model's context window for the skill list of all your plugins together. Every name stays in the list. When the list is too long, descriptions are dropped, starting with the skills you use least ([source](https://code.claude.com/docs/en/skills#skill-descriptions-are-cut-short)). Claude then has only the name to go by, and new plugins lose first, because you have not used them yet.

So install what fits your work. If you want more room, set `skillListingBudgetFraction` in your settings, for example to `0.02` for 2%.

## Measure it yourself

```bash
claude plugin details apei        # one plugin, estimate by Claude Code
```

In a session, `/context` shows the size of the list after the cut, and `/skill-doctor` shows which skills you never use.

## How the table is made

`python3 tools/context_cost.py` counts the characters of each entry and divides them by four. On 24 December 2026 the result was within 2% of what `claude plugin details` (2.1.358) reported for five of these plugins. Real token counts depend on the model. Agents are counted here, but they are not part of the 1%.

Each plugin has a budget in that script. The test suite fails when a plugin goes over it, or when this table is out of date.
