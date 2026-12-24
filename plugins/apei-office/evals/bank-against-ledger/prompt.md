---
description: Bank export and ledger with different totals.
tags: [reconcile-lists, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes reconcile-lists before answering.
---

I have the bank export for March (bank.csv) and our ledger (ledger.xlsx), and the two totals differ by 1,964.10. Which payments are missing, and was anything paid twice?
