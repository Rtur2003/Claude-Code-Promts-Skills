---
name: schedule-check
description: Calculates the critical path and float of a project plan (.xlsx, .csv, .json, Markdown table) and finds impossible dates, circular or missing dependencies, overbooked people, and missing buffers. Use when someone asks whether a deadline is realistic, what delays the project, or to review a schedule or Gantt plan.
argument-hint: "<plan.xlsx> [--start DATE] [--deadline DATE]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_schedule.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_schedule.py" *)
---

# Schedule check

Do not work out a critical path in your head. Twenty tasks with a few links have more routes than anyone tracks, and weekends and holidays shift each date. This script calculates the plan from durations and dependencies, puts it next to the dates people wrote down, and shows where the two disagree.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_schedule.py" plan.xlsx --deadline 2026-06-30
python3 "${CLAUDE_SKILL_DIR}/scripts/check_schedule.py" plan.csv --start 2026-03-02 --holidays holidays.csv
python3 "${CLAUDE_SKILL_DIR}/scripts/check_schedule.py" plan.csv --workdays sun-thu --all      # every task in the table
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = nothing that must be fixed, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, which is not a pass.

## What the plan needs

One row per task. The columns are found by name, in English or Turkish:

| Column | Examples |
|---|---|
| id, task | `7`, `Train the team` |
| duration | `5`, `5d`, `2 weeks`, `16h` (working time) |
| predecessors, depends on | `3`, `3,5`, `3FS+2d` (two days after 3 ends), `4SS` (starts together with 4) |
| start, finish, owner | optional, but only then can dates and workload be checked |
| optimistic, likely, pessimistic | optional, instead of one duration |

Microsoft Project files (`.mpp`) cannot be read. Ask for the Excel or CSV export, with the columns ID, Outline Level, Predecessors, and Resource Names. Rows for phases only sum up the tasks below them, so they are left out, and the output names them. They are recognised by the outline number or level, by a Summary column, or, when an export lost both, because nobody owns them and their dates are exactly those of the rows below. If one of them is a real task, give it an owner. When the plan exists only as a conversation or a picture, write it into a table first, show it to the person, and have the durations and links confirmed. The result is only as good as those.

If no holidays are given, ask for the country and take the dates from an official source. Do not write them from memory.

## What the findings mean

| Finding | Meaning |
|---|---|
| `cycle` | Tasks wait for each other in a circle |
| `missing-predecessor`, `duplicate-id` | A link that leads nowhere, or to two tasks |
| `date-against-dependency` | A task is dated before the one it waits for is done |
| `deadline`, `impossible-end` | The work does not fit before that date, or the plan's own dates end after the deadline |
| `finish-before-start`, `estimates` | Dates or estimates in the wrong order |
| `no-buffer` | It fits, and one late day breaks it |
| `overbooked` | One person is needed on several tasks at once |
| `duration-mismatch`, `no-duration`, `no-owner` | The plan contradicts itself or leaves something out |
| `open-end`, `loose-buffer`, `day-off` | LOW: nothing depends on the task, a buffer that protects nothing, work on a free day |

While a circle, a dead link, or a missing duration is in the plan, or when no task names a predecessor, no critical path is calculated, and the script says so under NOT CHECKED. Fix those first and run it again.

## Reading the table

- `earliest` and `finish` are the first possible dates. `latest` is the last day the task can start without moving the end.
- Without a start date the columns count working days: earliest 0 is the morning of day 1, finish 5 the evening of day 5.
- `float` is how many working days it can slip before the end moves. Zero means critical.
- `free` is how many days it can slip before any other task notices.

## How to talk about it

1. Answer the question first: does it fit, and with how much room? "It ends on 10 April, the day of the deadline, so there is no room at all."
2. Name the chain that decides it, in the words of the plan. Only a shorter task on that chain brings the end forward. Extra effort anywhere else does not.
3. Mention tasks with one or two days of float. They become the next critical path when they slip.
4. Offer choices with their price: cut scope, overlap two tasks (more risk), add people (rarely helps late), move the date. The decision belongs to the person.

## Traps

- An end date from the critical path is an optimistic one. When two parallel paths each have a 60% chance to be on time, [both are on time in only 36%](https://gaoinnovations.gov/schedule-guide/merge-bias-and-schedule-underestimation.html) of the cases. The chance that this script prints for three-point estimates looks at a single path, so it is too high as well.
- People are not part of the critical path calculation. Two critical tasks with the same owner cannot run at the same time, even when the plan says so. If `overbooked` hits critical tasks, the real end is later than the one shown.
- [Missing links and fixed dates](https://gaoinnovations.gov/schedule-guide/common-barriers-to-a-valid-critical-path.html) make a critical path meaningless. A plan with few links shows a short path because nothing waits for anything.
- Two weeks of work are not two weeks. Ask whether a duration means effort or elapsed time, and whether the person works on it full time.
- "80% done" says little. Ask for the remaining days.
- A buffer spread over all tasks gets used up in each of them. One visible buffer before the deadline protects the end.

## When not to use it

- For a list of tasks without durations or dependencies there is nothing to calculate. Help to estimate and link them first.
- For live planning with many projects and shared teams use a planning tool. This checks one plan at one moment.

## Limits

- Overbooking is counted at 100% per task unless the plan says otherwise, such as `Ann (50%)`. It is reported, not solved: the script does not move tasks.
- Progress and actual dates do not change the calculation. For a running project, enter the remaining durations.
- One calendar for all. Part-time weeks and different holidays per person are not covered.
- A month counts as 20 working days, a week as 5.

## Measured

On 24 December 2026: a published textbook network of 14 activities (44 weeks, critical path A-B-C-E-F-J-L-N) and the [PERT example on Wikipedia](https://en.wikipedia.org/wiki/PERT) (19.5 days) were reproduced exactly. On 3,000 random networks the result agreed with a second, independent calculation. Of 16 plans found in public repositories, 11 were calculated and 5 were reported as not or only partly checked, because of dead links, circles, or missing columns. After that run the rule was added that a plan in which no task names a predecessor counts as not checked.

## Remember

> The critical path says when the project can end if nothing goes wrong. Plan the date for the case that something does.
