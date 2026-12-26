---
description: Asks for burn rate numbers and a rule review.
tags: [slo-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes slo-check before answering.
---

We promise 99.9% over 28 days. In the last hour 360 of 24,000 requests failed, in the last five minutes 40 of 2,000. Should our page have fired, and are the rules in monitoring/alerts.yml right?
