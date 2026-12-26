---
description: Compares translated subtitles with the original before a video goes online.
tags: [caption-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes caption-check.
---

We publish the lecture video tomorrow. The English subtitles are in lecture.en.srt and a freelancer sent us lecture.tr.srt. I don't speak Turkish. Is anything missing in the Turkish file, and is it in sync?
