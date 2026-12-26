---
name: slo-check
description: Calculates error budgets and burn rates, says whether an alert would fire for given counts, and checks Prometheus rules, metric labels, and runbooks for mistakes. Use when writing or reviewing alerts, setting an SLO, asking how much downtime 99.9% allows, or when an alert fires too often or never.
argument-hint: "[path] | budget --slo 99.9 ... | burn --slo 99.9 --at 1h=bad/total ..."
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" *)
---

# SLO check

Burn rate arithmetic goes wrong without anyone noticing: the alert is valid, and it fires after the budget is gone, or never. The same is true for a runbook whose script was renamed. This script does the arithmetic exactly and reads rules, metric definitions, and runbooks together. It asks no Prometheus server.

## Do the arithmetic with it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" budget --slo 99.9 --window 30d --bad 4200 --total 10000000 --elapsed 12d
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" burn --slo 99.9 --window 28d --at 1h=360/24000 --at 5m=40/2000
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" burn --slo 99.9 --at 1h=360/24000 --at 5m=40/2000 --rule 1h,5m,14.4
```

`budget` says how much is allowed, used, and when it runs out. `burn` takes failed and total events per window and judges the three alerts of the [SRE workbook](https://sre.google/workbook/alerting-on-slos/) or your own. Do not calculate these in your head; run it, and show the line it printed.

## Check rules, labels, and runbooks

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py"                             # the project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" monitoring/ --base main     # what this branch adds, and HIGH findings it causes on older lines
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" . --slo 99.9                # what each error ratio alert costs in budget
python3 "${CLAUDE_SKILL_DIR}/scripts/check_slo.py" . --slo 99.9 --at 5m=30/2000 --at 1h=400/24000    # which would fire
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, or no alert fires; 1 = HIGH finding, an alert fires, or the budget is spent; 2 = something could not be read, or a window has no counts.

| Finding | Severity | Meaning |
|---|---|---|
| `sum-before-rate` | HIGH | `rate` over a sum: every restart looks like a spike |
| `quantile-without-le` | HIGH | `histogram_quantile` over `_bucket` series without `le` returns nothing |
| `short-range` | HIGH | The range holds fewer than two scrapes |
| `alert-too-late` | HIGH | The budget is gone before the alert can fire, or the threshold is over 100% |
| `dead-runbook` | HIGH, MEDIUM for a missing heading | The link leads nowhere |
| `stale-command` | HIGH, MEDIUM for a path that is only mentioned | A runbook names a script, make target, or npm script that is gone. Without a Makefile, a `package.json`, or the folder, the command is listed as not compared: check it by hand |
| `rate-of-gauge` | HIGH when the code declares a gauge, MEDIUM by name | A decrease counts as a reset |
| `raw-counter`, `gauge-function-on-counter`, `unknown-recording-rule` | MEDIUM | The alert sticks, jumps at restarts, or never fires |
| `high-cardinality` | MEDIUM | A label such as `user_id` or `request_id`: one time series per value |
| `no-for`, `no-runbook` | MEDIUM for alerts that page, else LOW | One finding per file |

Fix what makes an alert silent before what makes it noisy.

## Traps

- 14.4, 6, and 1 belong to a **30-day** window. For 28 days the same shares of the budget need 13.44, 5.6, and 0.93, and for 7 days 3.36, 1.4, and 0.23. `burn --window` prints them.
- A burn rate alert does not need `for`: the short window does that job. The rule is one twelfth of the long window.
- With little traffic, one failure pages. The workbook's example: 10 requests per hour, one failure, 13.9% of the monthly budget. The script warns when that is the case. Combine services, lengthen the window, or send synthetic requests.
- A high burn rate cannot fire for a loose objective: 14.4 times 10% is more than 100%.
- `histogram_quantile` over native histograms needs no `le`, because there are no buckets to keep. Do not "fix" those.
- `rate` needs counters, and [rate comes before sum](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate). A range of at least four scrape intervals survives one missed scrape.
- Prometheus advises [fewer than 10 values](https://prometheus.io/docs/practices/instrumentation/#do-not-overuse-labels) for most labels.
- An objective is a promise about users. Do not derive it from last month's numbers alone, and do not pick it for the team: offer what each value allows and let them choose.

## Limits and better tools

- It parses PromQL but does not know your series. [promtool](https://prometheus.io/docs/prometheus/latest/command-line/promtool/) checks syntax and runs unit tests for rules; [pint](https://cloudflare.github.io/pint/) asks a server whether a metric exists and how many series it has. [sloth](https://sloth.dev/) and [pyrra](https://github.com/pyrra-dev/pyrra) generate these alerts, which is better than writing them by hand.
- Whether an alert fires is judged only for error ratios over one window compared with a number. `--at` counts apply to every such alert.
- Links to other sites are counted, not opened. LogQL and Helm templates are listed as not checked.
- Labels in code are found for the Prometheus clients of Python, Go, JavaScript, and Java. OpenTelemetry attributes are not.

## Measured

On 23 December 2026, on the rule files of five projects not used while writing the rules (92 files, among them thanos, ceph, and mimir): one HIGH finding, a real `histogram_quantile` without `le` in the example alerts of Thanos. On seven projects that were used (286 files): one HIGH, a copy of the same alert. The burn-rate alerts that sloth and kube-prometheus generate are read correctly.

On 24 December 2026, after more gauge names and the runbook changes: 81 projects, among them the 1,273 rules of awesome-prometheus-alerts, gave no `rate-of-gauge`, and 27 HIGH `stale-command` in one project, where 21 of the 22 named files are nowhere in the repository and one has moved. Four wrong HIGH before that (a build result, and the runbook of an agent skill) are fixed.

## Remember

> An alert is good when it fires early enough to save the budget, and the person it wakes finds a runbook that still works.
