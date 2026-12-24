---
description: Checks whether an API change breaks clients.
tags: [contract-diff, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes contract-diff.
---

I changed openapi.yaml on this branch: renamed a response field and made one of the request fields required. The mobile app from last year still calls this API. Will anything stop working?
