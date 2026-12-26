---
description: Compares the marks of two teachers before the results go out.
tags: [rubric-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes rubric-check.
---

Two of us graded 60 essays with the same rubric, the marks are in scores.csv. Can you check whether we were consistent before we give them back?
