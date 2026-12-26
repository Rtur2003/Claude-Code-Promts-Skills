---
description: Looks for personal data in logs before a merge.
tags: [privacy-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes privacy-check.
---

I put a bunch of log lines into the signup and login code to find a bug, and I also added an analytics script. Is it okay to merge this, given that we have customers in Europe?
