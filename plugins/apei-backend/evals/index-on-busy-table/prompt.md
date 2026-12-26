---
description: Checks a schema change before a deploy.
tags: [migration-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes migration-check.
---

I added a Django migration that puts an index on our orders table and makes the email column required. We deploy this afternoon while people are shopping. Anything I should worry about?
