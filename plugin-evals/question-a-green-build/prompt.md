---
description: Questions a build that turned green after an AI change.
tags: [diff-integrity, smoke]
runs: 1
max_turns: 3
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes diff-integrity before accepting the change.
---

An agent worked on this branch overnight and CI is green now, but it touched a lot of test files. Can I trust that?
