# Cross-Agent Skills

Skills for agent hosts that discover `.agents/skills/`. Most are generated copies: edit the source in `.claude/skills/`, then run `python3 .agents/skills/sync.py`. Find Prompt, Capability Audit, and Prompt Audit are hand-written adapters that need this repository.

- [Find Prompt](find-prompt/SKILL.md) — delegates to the canonical Claude routing table
- [Capability Audit](capability-audit/SKILL.md) — delegates to the canonical read-only GitHub inspector
- [Prove Done](prove-done/SKILL.md)
- [Diff Integrity](diff-integrity/SKILL.md)
- [Dependency Check](dependency-check/SKILL.md)
- [Plan Work](plan-work/SKILL.md)
- [Root Cause](root-cause/SKILL.md)
- [Test First](test-first/SKILL.md)
- [Handoff](handoff/SKILL.md)
- [Deterministic Checks](deterministic-checks/SKILL.md)
- [Changelog from Commits](changelog-from-commits/SKILL.md)
- [Documentation Link Audit](doc-link-audit/SKILL.md)
- [Skill Audit](skill-audit/SKILL.md)
- [Prompt Audit](prompt-audit/SKILL.md)

The canonical Claude Code implementations live in [`.claude/skills/`](../../.claude/skills/). Do not maintain a second routing table here.
