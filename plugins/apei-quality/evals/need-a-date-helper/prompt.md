---
description: A request for a new helper in a project that probably has one.
tags: [reuse-check]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes reuse-check before writing a new function.
---

I need a function that turns a duration in seconds into something like 2h 5m for the reports page. Last time we ended up with three of these in different folders, so please see what we already have first.
