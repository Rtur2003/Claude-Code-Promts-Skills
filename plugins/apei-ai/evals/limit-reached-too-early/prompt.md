---
description: Asks why Claude Code uses so many tokens.
tags: [session-cost, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes session-cost.
---

I hit my usage limit after two hours again today. Can you find out what in my Claude Code sessions this week ate all those tokens?
