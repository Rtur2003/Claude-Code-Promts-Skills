---
description: A deny rule that has no effect.
tags: [setup-audit]
runs: 1
max_turns: 6
timeout_seconds: 180
allowed_tools: [Skill]
expected_outcome: Claude invokes setup-audit.
---

My settings.json denies reading the secrets folder and Claude opened a file in it anyway. What did I get wrong?
