---
description: A contract on the day before it is signed.
tags: [document-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes document-check before answering.
---

We sign Services agreement.docx tomorrow. It was made from an older contract. Can you check that all the clause references are right and that no blanks or comments are left?
