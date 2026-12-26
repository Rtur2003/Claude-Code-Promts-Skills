---
description: Compares translated files with the source language.
tags: [locale-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes locale-check.
---

I had the Turkish and Polish files in public/locales translated and one screen now shows {{name}} literally. What else is wrong with the translations?
