---
description: A branch with a coverage report, and a question about the new lines only.
tags: [change-coverage]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes change-coverage on the report.
---

The suite just ran and wrote coverage/lcov.info. The project is at 87% overall, but I only care about what this branch added since main. Which of the new lines did no test ever run?
