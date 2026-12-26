---
description: Asks for a check of API calls before a model upgrade.
tags: [claude-api-scan, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes claude-api-scan.
---

We want to move our summarizer from an older Claude to Opus 5.6 this week. Before I change the model name, can you check our code for anything the new model would reject? A colleague got a 400 about temperature yesterday.
