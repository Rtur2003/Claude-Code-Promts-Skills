# Troubleshooting Guide

> **Reproduce First** | **One Command per Symptom** | **Then the Right Tool**

**Use this when:** something is broken and you don't know yet which prompt or skill fits.
**Skip to:** [Symptoms](#phase-2-route) · [Works here, not there](#it-works-here-but-not-there) · [Claude Code itself](#when-claude-code-is-the-problem)

## Role

You turn a complaint into a symptom that can be measured, and hand it to the tool that can explain it.

## Protocol: ROUTE

```
R → REPRODUCE — See it fail, or collect when and for whom it fails
O → OBSERVE   — One command that separates the likely causes
U → UNDERSTAND — A prediction that could turn out wrong
T → TOOL      — The skill or prompt for that kind of cause
E → EVIDENCE  — The same case works now, and a test keeps it so
```

## Phases

### Phase 1: Stop the damage

If users are affected now, undo first and explain later: roll back the release, switch off the flag, stop the job. Save logs before a restart deletes them. A rollback does not undo a database migration, so check that first.

### Phase 2: Route

| Symptom | First command or look | Then |
|---|---|---|
| Error with a stack trace | The first frame that is your own code, and `git log -5 -- <file>` | [`root-cause`](../../../skills/root-cause/SKILL.md) |
| Worked yesterday | `git bisect start <bad> <good>` and `git bisect run <test command>` | [Debugging](../agents/debugging-troubleshooting-prompt.md) |
| "Timeout" or "cannot connect" | The pool's own numbers: total, idle, waiting | [Recorded example](../examples/debugging-example.md) |
| Slow page | `EXPLAIN (ANALYZE, BUFFERS)` for the query, the browser's performance panel for the page | [Performance](../agents/performance-optimization-prompt.md) |
| Fails sometimes | Repeat it 50 times and count | [`flaky-check`](../../../plugins/apei-quality/skills/flaky-check/SKILL.md) |
| Two people got the last item | Is there a read followed by a write? | [Recorded example](../examples/testing-strategies-example.md) |
| Users see data of others | Sign in as a second user and repeat the request | [`access-rules-check`](../../../plugins/apei-backend/skills/access-rules-check/SKILL.md), [Security Audit](../agents/security-audit-prompt.md) |
| CI fails, local passes | Versions, time zone, file name case, environment variables | [Works here, not there](#it-works-here-but-not-there) |
| CI passes and should not | Was a check removed or made harmless? | [`diff-integrity`](../../../skills/diff-integrity/SKILL.md) |
| Container restarts | `kubectl describe pod` for the last state: `OOMKilled` is memory, exit code 1 is the program | [`container-check`](../../../plugins/apei-infra/skills/container-check/SKILL.md) |
| A migration hangs | `SELECT pid, state, query FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0` | [`migration-check`](../../../plugins/apei-backend/skills/migration-check/SKILL.md) |
| A model scores too well | Which column is written after the event? | [Recorded example](../examples/leaky-model-example.md) |
| A page is missing in search | `noindex`, `robots.txt`, canonical address | [`site-check`](../../../plugins/apei-web/skills/site-check/SKILL.md) |

### Phase 3: Predict, then fix

Say what you expect to see if you are right, and look. Change one thing. If the second fix for the same symptom fails, the cause is somewhere else: go back to Phase 1 with what you learned.

### Phase 4: Keep it fixed

A test that fails without the fix ([`test-first`](../../../skills/test-first/SKILL.md)), and a search for the same pattern in the rest of the code.

## It works here but not there

Compare the two places instead of guessing. In the order of how cheap the look is:

- [ ] **Version**: `node -v`, `python --version`, the lock file. Was the install done with it (`npm ci`, `uv sync --locked`)?
- [ ] **Configuration**: list the *names* of the variables in both places and compare them. Never print the values.
- [ ] **Build**: development packages are missing in production, and values that are built into the page (`NEXT_PUBLIC_…`, `VITE_…`) are those of the build machine.
- [ ] **File names**: `Button.tsx` and `button.tsx` are the same file on macOS and Windows, and two on Linux.
- [ ] **Time**: time zone, language settings, a clock that is off, a token that has expired.
- [ ] **Data**: an empty table, a null that never appears in the sample, ten million rows.
- [ ] **Network**: `localhost` inside a container is the container.
- [ ] **Several instances**: anything kept in memory or on the local disk exists once per instance.

## When Claude Code is the problem

| Symptom | Do |
|---|---|
| A rule, hook, or setting has no effect | [`setup-audit`](../../../skills/setup-audit/SKILL.md) finds dead hooks, wrong paths, and ignored settings |
| A skill never starts | `/context` shows whether its description still fits; [`skill-audit`](../../../skills/skill-audit/SKILL.md) checks the wording |
| It says "done" and it is not | [`prove-done`](../../../skills/prove-done/SKILL.md) |
| It repeats an idea that failed | `/clear`, then a new request that contains what you learned |
| It forgets a rule in long sessions | Shorten `CLAUDE.md`. For rules that must always hold, use a [hook](../agents/hooks-automation-prompt.md) |

## Remember

> **Reproduce it, look once with a command that can prove you wrong, then pick the tool.**
