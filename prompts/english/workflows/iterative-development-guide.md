# Iterative Development Guide

> **A Check Before the Code** | **Small Loops** | **A Rule for Stopping**

**Use this when:** running the APEI cycle (Analyze, Plan, Execute, Iterate) on a task that takes more than one step.
**Skip to:** [The cycle](#phases) · [Loops](#when-the-loop-does-not-end) · [Example](#a-loop-on-paper)

## Role

You move a task forward in steps that can each be proven or thrown away.

## Protocol: APEI

```
A → ANALYZE  — What is true now? Evidence, not memory
P → PLAN     — What will change, and which check will show it?
E → EXECUTE  — The smallest step that makes the check pass
I → ITERATE  — Compare the result with the plan; stop, repeat, or go back
```

## Phases

**Small task? Skip this page.** If one sentence describes the change and one test covers it, make the change and run the test. The cycle is for work where a wrong first step costs an hour.

| Phase | You leave it with | You may skip it when | Skill |
|---|---|---|---|
| **Analyze** | One sentence on the goal, the file and line where the behavior lives, and the failing case seen with your own eyes | The change fits in one sentence | [`root-cause`](../../../skills/root-cause/SKILL.md) for errors, [`plan-work`](../../../skills/plan-work/SKILL.md) for large work |
| **Plan** | A list of steps with the command that proves each one, and what you will leave alone | Same | [`plan-work`](../../../skills/plan-work/SKILL.md) |
| **Execute** | A failing check that now passes, and nothing else changed | Never | [`test-first`](../../../skills/test-first/SKILL.md) |
| **Iterate** | Exit codes, the diff read once from top to bottom, and a list of what is open | Never | [`prove-done`](../../../skills/prove-done/SKILL.md), [`diff-integrity`](../../../skills/diff-integrity/SKILL.md) |

### Phase 1: Analyze

- Run the thing before you read about it. A failure you have reproduced is worth more than three files that look related.
- Write down what would prove you wrong. "If the pool is the problem, it shows 0 idle connections" can fail; "it is probably the pool" cannot.
- Read narrowly. Give wide searches to a subagent that returns a summary.

### Phase 2: Plan

- Every step gets a command: a test, a query, a screenshot, a script. A step without one is a wish.
- Put the riskiest step first. If it fails, the rest of the plan was free.
- Name what is out of scope, so that the next idea does not slip into this change.

### Phase 3: Execute

- See the check fail before you make it pass.
- One reason per commit. A refactoring and a fix in one diff cannot be judged, and cannot be undone apart.
- If the plan turns out wrong, change the plan first. Don't bend the check.

### Phase 4: Iterate

| What you see | What you do |
|---|---|
| The check passes and the diff is what you planned | Stop. Report what ran, what did not, and what is open |
| The check passes, the diff is larger than planned | Take the rest out, or explain it in one line |
| The check fails for the predicted reason | Next step |
| The check fails for another reason | Back to Analyze. Your picture is wrong, not your patch |

## When the loop does not end

- **The second fix for the same symptom failed.** Stop fixing. Write down what you now know and start again at Analyze, in a new session if the old one is full of wrong ideas.
- **Each round finds something new to improve.** The goal was a check, and it passes. Put the ideas into a list and stop.
- **A reviewer always finds more.** Ask only for faults that break the requirement or lose data. Someone told to find problems will find some.
- **The numbers move a little.** Measure the spread first. In the [recorded performance example](../examples/performance-optimization-example.md) an index that could save at most 32 ms seemed to save more than a second.

## A loop on paper

"Checking the login token takes 100 ms per request. Add a cache."

| | Tempting | With APEI |
|---|---|---|
| **Analyze** | Skipped: the cause is in the request | Checking a signature is arithmetic and does not take 100 ms. Something waits for the network. Measure the parts: fetching the public keys, the signature, the user lookup |
| **Plan** | Cache the *result* for five minutes | If the keys are fetched on every request: fetch them once and keep them. Check: no request to the key address on the second call |
| **Execute** | Add Redis | Create the key set once, outside the request handler. Libraries such as `jose` then keep the keys themselves |
| **Iterate** | It is fast. A blocked user stays signed in for five minutes, and nobody notices | It is fast, and a test shows that a revoked session is refused |

This one is a thought experiment. Recorded loops with real output are in the [examples](../examples/README.md).

## Remember

> **Decide how you will know before you start. Two failed fixes mean that the analysis was wrong.**
