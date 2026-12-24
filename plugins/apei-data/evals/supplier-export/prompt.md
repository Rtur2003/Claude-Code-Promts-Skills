---
description: A CSV export from a Turkish supplier.
tags: [table-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes table-check before answering.
---

The supplier sent orders_2025.csv from their Excel. Before I load it into our database, can you see if anything is wrong with it? The totals looked odd last time.
