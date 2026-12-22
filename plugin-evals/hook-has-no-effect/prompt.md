---
description: A hook in the project setup never fires.
tags: [setup-audit, smoke]
runs: 1
max_turns: 6
timeout_seconds: 180
allowed_tools: [Skill]
expected_outcome: Claude invokes setup-audit.
---

I added a PreToolUse hook to .claude/settings.json last week to stop edits to migrations, but Claude still edits them. Why does it do nothing?
