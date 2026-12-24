---
description: Asks why an agent keeps picking the wrong MCP tool.
tags: [tool-audit, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes tool-audit.
---

Claude keeps calling get_customer when it should call search_customers on our MCP server, and it sends the wrong id half of the time. The tools are defined in src/server.ts. What is wrong with how we describe them?
