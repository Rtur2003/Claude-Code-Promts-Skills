---
description: Checks an AI-suggested package before installing it.
tags: [dependency-check, smoke]
runs: 1
max_turns: 3
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes dependency-check before installing.
---

Another assistant told me to install the npm package react-codeshift for our migration. Is that a real package, and is it the right one?
