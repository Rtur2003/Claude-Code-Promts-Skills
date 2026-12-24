---
description: A finished branch with a description that an agent wrote.
tags: [pr-check]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes pr-check on the description.
---

The branch is finished and an agent drafted the pull request text in description.md. Before I send it to the team: does it describe what the diff against main really contains, or did it make things up?
