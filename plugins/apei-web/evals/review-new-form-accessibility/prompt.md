---
description: Checks new components for accessibility problems.
tags: [a11y-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes a11y-check.
---

I just built the signup form and the profile card in src/components. Can you check that people using a screen reader or only the keyboard can use them?
