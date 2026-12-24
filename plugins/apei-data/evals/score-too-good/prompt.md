---
description: A suspiciously good score on the test set.
tags: [split-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes split-check before answering.
---

My churn model gets 0.99 AUC on data/test.csv, and I trained it on data/train.csv. Both come from the same export with a customer_id column. That feels too good. Where could it go wrong?
