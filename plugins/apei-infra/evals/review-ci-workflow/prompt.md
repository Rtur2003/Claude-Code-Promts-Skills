---
description: A workflow that comments on pull requests from forks.
tags: [workflow-audit, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes workflow-audit before answering.
---

I added .github/workflows/preview.yml so that pull requests from forks get a preview deployment and a comment. It uses pull_request_target because the job needs our deploy token. Can you look over the workflow before I merge it?
