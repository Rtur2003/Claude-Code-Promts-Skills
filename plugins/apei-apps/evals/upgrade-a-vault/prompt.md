---
description: Checks an upgradeable contract before the upgrade.
tags: [solidity-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes solidity-check.
---

We are about to upgrade our staking vault behind the proxy. I added two variables to the contract. Is the upgrade safe?
