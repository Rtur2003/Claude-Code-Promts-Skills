---
description: Checks the built site before launch.
tags: [site-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes site-check.
---

We go live tomorrow. The Astro build is in dist. Anything broken, or anything that would keep the pages out of Google?
