---
name: plan-work
description: Use when a change spans several files or steps, when the request leaves room for more than one reading, when the user wants an idea or design questioned, or when work will be handed to another session or a subagent — before editing code, so that scope, order, and proof are agreed first.
argument-hint: "[what to build or change]"
---

# Plan Work

A plan is worth writing when it changes what you do. For a typo, a rename, or a one-file fix with an obvious test, skip this and make the change.

## 1. Read before proposing

Open the code that will change, one caller, and its tests. Search for something that already does the job. Note the project's real commands from `package.json`, the CI workflow, or `CLAUDE.md`. Every claim in the plan about existing code needs a `file:line` you have read.

## 2. Settle what is open

List the decisions that would change the plan, and answer from the code or the documentation what can be answered there. A fact you could look up is never a question for the user. For a library call you are not sure about, read the documentation of the version in the lockfile.

What remains is the user's to decide. Put all questions that can be answered now in one message, numbered, each with the option you recommend and what it costs, worded so that "yes" accepts it:

> 1. Should a failed refund be retried? I suggest three times, then an alert. Without a retry, support handles about every timeout by hand.

Hold back a question that depends on another answer until you have that answer. Repeat until no open question would change the plan. If the user only wants the idea tested, stop there and write down what was decided.

For everything else pick the ordinary choice and record it as an assumption.

## 3. Write the plan

Keep it to one page:

```markdown
# <Outcome in one sentence>

**Done when**
- [ ] <behavior someone can observe> — proof: `<command>` or <manual check>

**Not included:** <the nearby things a reader might expect>
**Assumptions:** <choices made without asking>

## Steps
1. <change> in `path/file.ts` — proof: `<command>`, expect <result>
2. ...

**Riskiest part:** <what could make this plan wrong, and which step finds out>
**Undo:** <how to back out once it is live; required for data, schema, and API changes>
```

Order the steps so that the riskiest assumption is tested first, and so that the project works after every step. Each step should be small enough to review as one diff.

## 4. Attack it once

Before showing the plan, look for: a step with no proof, an acceptance line no step produces, a second place that needs the same change, a migration that breaks the version still running, and any step the outcome does not need. Fix what you find.

## 5. Get agreement, then follow it

Show the plan and wait if the user asked for one, or if the work is expensive to undo. While working, tick a step only after its proof has run. If reality contradicts the plan, change the plan in writing and say so; do not drift from it silently.

When every step is ticked, use the `prove-done` skill against the "Done when" list.

## Remember

> Every step names its proof. A step you cannot check is a hope, not a step.
