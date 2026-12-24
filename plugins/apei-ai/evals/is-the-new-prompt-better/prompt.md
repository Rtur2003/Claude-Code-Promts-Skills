---
description: Asks whether an eval result is a real improvement.
tags: [agent-eval, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes agent-eval.
---

I ran 25 test questions against the old and the new system prompt, the results are in results.jsonl. The new one passes 19, the old one 16. Can we say that the new prompt is better?
