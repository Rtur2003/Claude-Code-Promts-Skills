# CLAUDE.md

@../AGENTS.md

## Claude Code only

- Route a task with `/apei:find-prompt <task>` (start with `claude --plugin-dir .`) before opening prompts by hand.
- The hooks in `hooks/hooks.json` load only when the repository runs as a plugin: `claude --plugin-dir .`
- Before reporting a change to this repository as done, run the commands in AGENTS.md and paste their exit codes.
