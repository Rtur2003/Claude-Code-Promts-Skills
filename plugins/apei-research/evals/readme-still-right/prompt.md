---
description: Compares the documentation with the code before a release.
tags: [doc-drift, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes doc-drift.
---

We renamed a few npm scripts and environment variables this month. Is what the README and the runbooks say still right before we release?
