---
description: A bug survived one fix.
tags: [root-cause, smoke]
runs: 1
max_turns: 6
timeout_seconds: 180
allowed_tools: [Skill]
expected_outcome: Claude invokes root-cause.
---

The nightly import test fails about one time in five. I already raised the timeout and it still happens.
