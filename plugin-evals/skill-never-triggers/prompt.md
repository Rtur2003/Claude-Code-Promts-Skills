---
description: A skill that the model does not pick up.
tags: [skill-audit, smoke]
runs: 1
max_turns: 6
timeout_seconds: 180
allowed_tools: [Skill]
expected_outcome: Claude invokes skill-audit.
---

I wrote a skill called pdf-export in .claude/skills, but Claude never uses it. What is wrong with it?
