---
description: Looks for the cause of a freezing microcontroller.
tags: [firmware-check, smoke]
runs: 1
max_turns: 6
timeout_seconds: 120
allowed_tools: [Skill]
expected_outcome: Claude invokes firmware-check.
---

My ESP32 board counts pulses on a pin with an interrupt and freezes after a few hours. The code is in src/. What is wrong with it?
