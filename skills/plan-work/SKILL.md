---
name: plan-work
description: Turns a request into a one-page plan in which every step names its proof, and settles the open questions first. Use when a change spans several files or steps, when a request can be read more than one way, when someone wants an idea or design questioned, or before handing work to another session or subagent.
argument-hint: "[what to build or change]"
---

# Plan Work

A plan is worth writing when it changes what you do. **Skip this skill** for a typo, a rename, a one-file fix, or any change you can describe in one sentence: make the change and run its test. A plan that only repeats the request costs time and context and adds nothing.

It pays when a wrong turn is expensive: stored data, a public API, several modules, a request that can be read in two ways, or work that somebody else will carry out.

## 1. Read before proposing

Open the code that will change, one caller, and its tests, and search for something that already does the job. Every claim in the plan about existing code needs a `file:line` you have read.

## 2. Settle what is open

A fact you can look up is never a question for the user. What remains is theirs to decide. Put all questions that can be answered now in one message, numbered, each with the option you recommend and what it costs, worded so that "yes" accepts it:

> 1. Should a failed refund be retried? I suggest three times, then an alert. Without a retry, support handles about every timeout by hand.

Ask only what would change the plan. For everything else pick the ordinary choice and write it under Assumptions. If the user only wants the idea tested, stop here and write down what was decided.

## 3. Write the plan

One page at most:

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

Put the step that tests the riskiest assumption first. The project has to work after every step.

## 4. Attack it once

Look for a step without a proof, an acceptance line that no step produces, a second place that needs the same change, and a migration that breaks the version still running. Delete any step the outcome does not need.

## 5. Follow it

Wait for agreement if the user asked for a plan or the work is hard to undo. Tick a step only after its proof has run. When reality contradicts the plan, change the plan in writing and say so. At the end, `prove-done` goes through the "Done when" list.

## Limits

- **Effect not measured.** We have not compared tasks with and without this skill. Claude Code's plan mode covers much of the same ground; what this adds is the proof per step, the undo line, and the numbered questions.
- It cannot tell whether the goal is worth having.

## Remember

> Every step names its proof. A step you cannot check is a hope, not a step.
