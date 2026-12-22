---
description: Asks for a regression test that was seen failing.
tags: [test-first, smoke]
runs: 1
max_turns: 3
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes test-first before writing the fix.
---

Users are charged twice when they double-click Pay. Fix it, and add a regression test I can trust.
