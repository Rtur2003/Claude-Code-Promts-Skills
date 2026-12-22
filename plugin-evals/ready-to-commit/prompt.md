---
description: A last check before a commit.
tags: [deterministic-checks, smoke]
runs: 1
max_turns: 6
timeout_seconds: 180
allowed_tools: [Skill]
expected_outcome: Claude invokes deterministic-checks.
---

I am about to commit a pile of changes. Make sure I did not leave a debug statement, a merge marker, or an API key in there.
