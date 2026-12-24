---
description: Tests and code came from the same agent.
tags: [mutation-check]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes mutation-check before it calls the tests good.
---

You wrote the discount calculation and its tests in one go, and all of them pass. How do I know they would catch a mistake? If somebody mixes up a less-than sign in there, would any of them go red?
