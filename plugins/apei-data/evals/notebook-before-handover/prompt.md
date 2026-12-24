---
description: A notebook that has to run on a colleague's computer.
tags: [notebook-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes notebook-check before answering.
---

I want to hand analysis/churn.ipynb over to a colleague today. It works on my machine, but I jumped around between the cells a lot. Will she get the same results when she opens it?
