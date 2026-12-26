# Capability Ecosystem Discovery Guide

> **Find** | **Read Before Installing** | **Try Small** | **Remove Cleanly**

**Use this when:** deciding whether to install, build, or skip a skill, plugin, MCP server, or hook bundle.
**Skip to:** [Where to look](#phase-1-where-to-look) · [Compare](#phase-2-compare) · [Install](#phase-3-install-and-try) · [Process packs](#do-process-packs-help) · [Build it yourself](#when-to-build-instead)

Checked on 24 December 2026 against the [official marketplace page](https://code.claude.com/docs/en/plugins/anthropic-marketplaces) and the [security page](https://code.claude.com/docs/en/plugins/security).

## Role

You find the smallest capability that closes a gap the user really has. You read what it would run before it runs, and you say which of these you did: found it, read it, installed it, tried it.

## Protocol: SCOUT

```
S → SPECIFY   — The gap, and one task that would prove it closed
C → COLLECT   — Built in, official, vendor, then independent repositories
O → OPEN      — Read the exact version you would install
U → UNDERCUT  — One specialized rival against the popular one
T → TRIAL     — Narrow scope, one real task, a way back
```

## Phases

### Phase 1: Where to look

1. **Claude Code itself.** Many popular add-ons repeat something that now ships: plan mode, `/rewind`, `/loop`, worktrees, `/code-review`, background agents. See [native features](claude-code-native-features-guide.md).
2. **The official marketplace**, `claude-plugins-official`, present by default. Most entries come from vendors and other authors, not from Anthropic.
3. **The vendor** of the system you want to reach. A hosted server with OAuth beats a community wrapper that wants your token.
4. **The [MCP Registry](https://registry.modelcontextprotocol.io)**: it proves who published a server, not that it is good. The [reference servers](https://github.com/modelcontextprotocol/servers) are examples, not production software.
5. **Independent repositories.** Search for the failure ("agent deletes tests to pass"), not only the category ("best Claude skills"). Small, specialized projects don't rank.

Two marketplaces that tutorials still name are deprecated: `claude-community` and `claude-code-plugins`. Use the official one.

### Phase 2: Compare

Run `capability-audit owner/repo another/repo`. It reads both without installing: hooks, hosts, unapproved shell access, downloaded or encoded code, credential reads, hidden text. It judges nothing, so then read the files it points at and every `SKILL.md` yourself. A harmful skill needs no trick; it can ask in plain words.

| Compare by, in this order | Evidence |
|---|---|
| Fit | It does your one task. The other thirty features are cost |
| Reach | Hooks, servers, network, `allowed-tools`, what leaves the machine |
| Context cost | `claude plugin details <name>`: what every session pays |
| Proof | Tests or evals you can read, not numbers in a README |
| Upkeep | Last meaningful commit, answered issues, who owns it, license |
| Exit | Can you remove it and keep your data and habits? |
| Popularity | Last, and only between equals |

**Stop, whatever the score:** it hides what it sends or needs, it pulls an unpinned executable, a guard fails open when a tool is missing, or there is no license.

### Phase 3: Install and try

1. Pin what you read: `capability-audit --lock` writes a hash of each file, `--check-lock` shows what an update changed. An update is new code from whoever has the account now.
2. Choose local or project scope first, not user scope.
3. Try one task it should handle and one it should leave alone.
4. Compare with the same task without it. If you can't tell the difference, remove it.
5. After two weeks, look at `/usage` and `/skills`. What was never used goes.

## Do process packs help?

Packs that prescribe a way of working (brainstorm, plan, test first, review) are the most popular kind. What we know, read on 24 December 2026:

| Study | Result | Mind |
|---|---|---|
| [RELAI](https://relai.ai/blog/1-2m-github-stars-6-skills-most-made-claude-code-codex-and-antigravity-worse), 17 December 2026: six packs, among them superpowers, on 15 real bug fixes, four agents, three runs each | 18 of 24 pairs of pack and agent gave fewer merge-ready fixes than no pack, 2 the same, 4 more. With Opus 5.5: 20 of 45 without, 16 to 22 with. Four of the six cost 14 to 48% more there | The author sells evaluation tools. The sample is small, so single gaps can be noise. Planning, brainstorming, and review skills were not tested, nor work with a person who answers |
| [SkillsBench](https://arxiv.org/abs/2602.12670), revised June 2026: 87 tasks in 8 fields, 18 setups | Curated skills raised the pass rate from 33.9% to 50.5%. Those with at most three modules beat larger bundles. In the [first version](https://arxiv.org/html/2602.12670v1) the gain was 4.5 points in software and 51.9 in healthcare | The skills were chosen to fit the task, which a general pack is not |

Our reading: a skill helps when it holds something the model does not know, such as your codebase, a rare format, or a rule of your field. General steps it already follows. So:

- **No ceremony for small tasks.** No brainstorm, no written plan, no reviewer for a change that one test covers. That holds for our own `plan-work`, `root-cause`, `handoff`, and `test-first` too, whose effect nobody has measured.
- Take a process pack when a team wants the same steps from everybody, or when you keep correcting the same omission. Then compare it on your own finished tasks, as described in [Measure](best-practices-customization-guide.md#phase-4-measure).

## When to build instead

Build when the gap is a rule or procedure of your team (a [skill](../agents/agent-skills-prompt.md) of thirty lines), when the only candidate brings a server for something a CLI does, or when you need a tenth of a large bundle. Install when it wraps a changing external system, or when someone else keeps a rule set current that you would not.

## Remember

> **Every extension costs context in each session and trust forever. Add the one that closes a gap you can name, and remove what you don't use.**
