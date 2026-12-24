---
description: A package minutes before its publication.
tags: [release-check]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes release-check before anything is published.
---

I am about to run npm publish for version 2.3.0 of our library. Can you first look at what would end up in the tarball? A colleague once published his .env that way.
