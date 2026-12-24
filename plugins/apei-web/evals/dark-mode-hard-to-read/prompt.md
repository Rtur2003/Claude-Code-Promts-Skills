---
description: Measures theme colors after dark mode was added.
tags: [theme-contrast, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes theme-contrast.
---

I added dark mode to our Tailwind theme in app/globals.css and some of the gray text is hard to read. Do our colors pass AA?
