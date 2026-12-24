---
description: A dbt model that reports too much revenue.
tags: [pipeline-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes pipeline-check before answering.
---

Since we joined the shipments into models/marts/fct_revenue.sql, the monthly revenue in the dashboard is about twice what finance has. dbt run and dbt test are green. What is going on in our dbt project?
