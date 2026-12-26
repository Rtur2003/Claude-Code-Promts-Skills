---
description: A contract that came back from the other side.
tags: [document-diff, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes document-diff before answering.
---

The supplier sent our contract back. Ours was agreement-v3.docx, theirs is agreement-v4.docx. What did they change that matters, and did they change anything without marking it?
