---
description: Complains that rules in CLAUDE.md are ignored.
tags: [enforce-rules, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes enforce-rules.
---

Our CLAUDE.md has about 80 rules by now and Claude still uses `any` and commits with --no-verify. Which of these rules should be real checks instead of text?
