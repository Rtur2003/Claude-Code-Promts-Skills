---
description: Asks for a decision on a running A/B test.
tags: [experiment-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes experiment-check before answering.
---

Our checkout test has been running for five days. Control: 480 orders from 12,000 visitors, variant: 560 from 12,400. We planned 20,000 visitors in each group. The product manager wants to ship the variant today. Can we?
