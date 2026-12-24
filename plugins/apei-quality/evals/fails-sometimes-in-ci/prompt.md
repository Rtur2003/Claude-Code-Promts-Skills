---
description: A test that passes on retry and a fix that is claimed too early.
tags: [flaky-check]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes flaky-check before it says the test is fixed.
---

test_checkout_timeout fails every now and then in CI and goes green when I hit retry. I raised a wait yesterday and it passed since. Is it fixed now?
