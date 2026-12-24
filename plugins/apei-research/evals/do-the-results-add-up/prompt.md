---
description: Recomputes the reported statistics of a manuscript before it is submitted.
tags: [stats-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes stats-check.
---

I submit manuscript.docx on Friday. The results section went through many rounds of editing, and I'm afraid that some of the t-tests and p-values no longer belong together. Can you go through the numbers and tell me if anything doesn't add up?
