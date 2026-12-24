---
description: Asks for a look at a saved Terraform plan before applying it.
tags: [plan-risk, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes plan-risk before answering.
---

I saved the output of terraform show -json as plan.json. It is 9,000 lines long. Is it safe to apply this to production, or will something get destroyed?
