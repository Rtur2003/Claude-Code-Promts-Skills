# Archived Agent Prompts

Five prompts were retired and deleted on 24 December 2026. This page says what to use instead. The old texts are in the git history; don't run commands from them, because some name packages that do not exist.

| Retired prompt | Use now |
|---|---|
| Error Analysis | [Debugging & Troubleshooting](../debugging-troubleshooting-prompt.md); the `root-cause` skill for the method |
| Project Workflow | [Agent System](../claude-agent-system-prompt.md); the `plan-work` skill; [Full-Stack Development](../fullstack-development-prompt.md) for a new project |
| Integration Guardian | [Code Review](../code-review-prompt.md) for missed callers; the `contract-diff`, `reuse-check`, and `prove-done` skills |
| Claude Code Token Optimization | [Claude Code Workflow](../claude-code-workflow-prompt.md), [Thinking & Planning](../claude-code-modes-prompt.md), [Model Selection](../../workflows/model-selection-guide.md); the `session-cost` skill |
| Prompt Chaining | [Multi-Agent Orchestration](../multi-agent-orchestration-prompt.md), including workflows shipped in a plugin |

A prompt is retired when another prompt says the same, when a skill does the job with a check that runs, or when loading it changes nothing in the result. The file is deleted, and it gets a row here with its replacement.
