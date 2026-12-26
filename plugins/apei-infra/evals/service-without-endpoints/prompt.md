---
description: A Kubernetes Service that returns no endpoints.
tags: [container-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes container-check before answering.
---

Our new checkout service returns 503 after the deploy, and kubectl says the Service has no endpoints. The manifests are in k8s/. What is wrong with them?
