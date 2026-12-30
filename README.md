# APEI for Claude Code

**Find out whether AI-written work really holds up. In code, data, documents, and research.**

An agent can make a build green by fixing the code, or by skipping the test. It can cite a paper that exists, or one that sounds right. This library gives Claude Code, and your CI, small scripts that tell the difference: 63 skills in ten plugins, safety hooks, review agents, and specialist prompts.

- **The checks run without a model.** 59 of the 63 skills bring a script with exit codes. The same input gives the same answer, apart from the checks that ask a registry or run your own commands. A run costs no tokens beyond the output that Claude reads.
- **No packages to install.** The scripts use Bash, awk, git, and the standard library of Python 3.10 or newer.
- **Measured, with the misses.** [What was measured](docs/evidence-status.md) lists each skill, the projects it ran on, its false alarms, and what nobody has measured yet.
- **"Not checked" is never "clean".** Exit code 0 means checked, 1 means a finding, 2 means that something could not be checked.

New here? [**Start here**](docs/start-here.md) has one table: your field, what to install, what to type first.

## Install

In Claude Code 2.1.295 or later:

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
/plugin install apei-web@claude-code-prompts
```

The first line installs the core. Add only the packs you need, because [each one takes space in every session](docs/context-cost.md). The scripts need Python 3.10 or newer; on Windows also [Git for Windows](https://git-scm.com/downloads/win), because the full hooks run in Git Bash; without it you get a smaller guard that asks more often. [Codex, Copilot, Cursor, Gemini CLI, and other tools](docs/install.md) can use the skills, but not the hooks. Updating and removing is on the same page.

Coming from 3.x or 2.x? See the [changelog](CHANGELOG.md).

## See it work

Try it without a project of your own: ask Claude to "run the diff-integrity demo", or see what it would have said about your last 50 commits with `/apei:diff-integrity --replay 50`.

An agent was asked to fix a failing payment test. The build is green again. This is what `diff-integrity` says about the diff:

```text
HIGH   .github/workflows/ci.yml:5  [unfailable-step] the exit code of this check is thrown away
         - run: npm test || true
HIGH   package.json:4  [lowered-threshold] lines went from 85 to 60
HIGH   src/pay.test.ts:3  [skipped-test] a test was disabled
HIGH   src/pay.test.ts:4  [empty-assertion] this assertion cannot fail
```

`dependency-check`, on packages an agent might suggest:

```text
HIGH   [not-found] pypi:requsts does not exist on PyPI; the name may be invented, and anyone could register it
HIGH   [removed-malware] npm:axois the registry replaced this package with a security placeholder
HIGH   [removed-version] npm:chalk@5.6.1 version 5.6.1 was published on 2025-09-08 and later removed
```

And from the packs, each on a small sample:

```text
HIGH   Costs!F4  [typed-over-formula] 4,800 typed; formula would give 5,100              apei-office
HIGH   aws_db_instance.main  [data-loss] Replacing it destroys the old resource          apei-infra
HIGH   test.csv:602  [same-rows] 45 of 645 test rows also stand in the training data     apei-data
HIGH   [altered-quote] would [source: not -> draft: never] ship it again                 apei-research
```

These are real outputs, shortened. [Recorded walkthroughs](prompts/english/examples/README.md) show whole sessions.

## What is inside

### The core: `apei`

Claude picks these skills up when they fit. You can also call them by name, for example `/apei:prove-done`.

| Skill | Answers |
|---|---|
| [`prove-done`](skills/prove-done/SKILL.md) | "Is it really done?" Finds the project's own checks, runs them, and reports real exit codes with a fingerprint of the code they ran on |
| [`diff-integrity`](skills/diff-integrity/SKILL.md) | "Did it pass because the code is right?" Skipped tests, removed assertions, hidden errors, weaker comparisons, a "fix" that only changes the expected value, CI steps that cannot fail |
| [`dependency-check`](skills/dependency-check/SKILL.md) | "Does this package exist?" Asks ten registries, from npm and PyPI to Maven Central, and spots placeholders that somebody registered under a name AI models invent |
| [`setup-audit`](skills/setup-audit/SKILL.md) | "Why does my hook or CLAUDE.md do nothing?" Dead hooks, rules that never match, stale commands, passwords in permission rules |
| [`deterministic-checks`](skills/deterministic-checks/SKILL.md) | "Is this safe to commit?" Credentials, private files, conflict markers, leftovers |
| [`test-first`](skills/test-first/SKILL.md) | "Can this test fail at all?" Runs it against the old code |
| [`plan-work`](skills/plan-work/SKILL.md), [`root-cause`](skills/root-cause/SKILL.md), [`handoff`](skills/handoff/SKILL.md) | Short workflows: a plan whose steps name their proof, a bug's cause before its fix, a note the next session can verify |
| [`find-prompt`](skills/find-prompt/SKILL.md) | "Which prompt or skill fits?" `/apei:find-prompt add OAuth to our API` |
| [`capability-audit`](skills/capability-audit/SKILL.md), [`skill-audit`](skills/skill-audit/SKILL.md) | What a stranger's plugin could do before you install it, and why your own skill is never chosen |
| [`changelog-from-commits`](skills/changelog-from-commits/SKILL.md), [`doc-link-audit`](skills/doc-link-audit/SKILL.md) | Release notes from Conventional Commits, and broken links in Markdown |

### The packs

| Plugin | Skills |
|---|---|
| [`apei-quality`](plugins/apei-quality/README.md) | `mutation-check` breaks your code to see if a test notices, `change-coverage`, `flaky-check`, `reuse-check`, `pr-check` for text that promises more than the diff holds, `release-check` |
| [`apei-backend`](plugins/apei-backend/README.md) | `migration-check` for locks and rewrites, `contract-diff` for OpenAPI, GraphQL, and protobuf, `access-rules-check` for Supabase and Firebase, `privacy-check` |
| [`apei-web`](plugins/apei-web/README.md) | `a11y-check`, `theme-contrast`, `locale-check`, `site-check`, and `frontend-design`, a guide |
| [`apei-infra`](plugins/apei-infra/README.md) | `workflow-audit` for GitHub Actions and AI agents in CI, `plan-risk` for Terraform and CloudFormation plans, `container-check`, `slo-check` |
| [`apei-data`](plugins/apei-data/README.md) | `notebook-check`, `split-check` for leaks into the training data, `experiment-check` for A/B tests, `table-check`, `pipeline-check` for dbt and Airflow |
| [`apei-office`](plugins/apei-office/README.md) | For people who do not program: `workbook-check` for Excel, `reconcile-lists`, `document-check` and `document-diff` for contracts, `schedule-check`, `deck-check` for slides |
| [`apei-research`](plugins/apei-research/README.md) | `quote-check`, `reference-check`, `doc-drift`, `spec-check`, `rubric-check` for grading, `stats-check` for p-values and impossible means, `caption-check` for subtitles, and `research-brief`, a guide |
| [`apei-ai`](plugins/apei-ai/README.md) | `claude-api-scan` for calls that current models refuse, `tool-audit` for MCP servers, `agent-eval`, `enforce-rules`, `long-run`, `session-cost` |
| [`apei-apps`](plugins/apei-apps/README.md) | `mobile-release`, `desktop-check` for Electron and Tauri, `firmware-check`, `game-check`, `solidity-check` |
| [`apei-all`](plugins/apei-all/README.md) | All of them in one step |

### Review agents and workflows

Each agent starts with a clean context, so it judges the work and not the story behind it. They are told to change nothing, but all except `research-verifier` can run commands.

| Agent | Job |
|---|---|
| [`diff-reviewer`](agents/diff-reviewer.md) | Real defects in a finished change. An empty review is a valid answer |
| [`claim-verifier`](agents/claim-verifier.md) | Tries to prove "fixed", "tested", or "handles X" false |
| [`security-reviewer`](agents/security-reviewer.md) | Traces untrusted input to its effect and reports only paths that work |
| [`research-verifier`](agents/research-verifier.md) | Checks a written report against its sources |

[Three workflows](docs/workflows.md) use many agents for one job: `/apei:verify-findings`, `/apei:check-claims`, and `/apei:sweep-change`. They are tested with stand-ins and have not been run with real agents yet.

### Hooks

Installed with the core. All are active in every session except the two marked "off by default":

| Hook | What it does |
|---|---|
| Irreversible commands | **Denies** recursive deletes of root, home, and system folders, and disk formatting. **Asks** before force-push, `reset --hard`, `terraform destroy`, `DROP TABLE`, `curl \| bash`, publishing, and similar. Reads through `sudo`, `bash -c`, `$(...)`, PowerShell, and commands that a skill injects (from Claude Code 2.1.332). Stays quiet for `rm -rf node_modules` |
| Credentials | Denies writing a live-looking key into a file, also through the shell. A `.env` that git ignores is allowed, and so is an edit that removes a key |
| Secret files (off by default) | Blocks printing `.env` files, private keys, and stored logins into the conversation |
| Integrity gate (tells you, does not block) | When Claude finishes, looks for skipped tests, removed assertions, and checks that cannot fail in the change. Silent without a serious finding. Set `integrity_gate` to `on` and Claude has to repair or explain it first |
| Proof gate (off by default) | If Claude finishes with code edits that no passing check covers, sends it back once to run the check or to say what is not verified |

If a guard script fails to run, the call is blocked instead of let through. The hooks catch accidents; they are not a sandbox. [SECURITY.md](SECURITY.md) lists their limits, what Claude Code's auto mode already covers, and everything that uses the network.

## Use it in CI, with any coding agent

```yaml
name: Diff integrity
on: pull_request
permissions:
  contents: read
jobs:
  integrity:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: Rtur2003/Claude-Code-Promts-Skills@v4.0.2
        with:
          checks: diff-integrity dependency-check workflow-audit
```

For a workflow that holds secrets, pin the action to the commit of the release instead of the tag. The job fails on a HIGH finding and marks the lines in the pull request. Eight checks are available, with SARIF output: [all inputs](skills/diff-integrity/references/action.md). If an edit is right, write the reason next to it, and it moves to an "allowed" list for the reviewer: `// @ts-ignore -- integrity-allow: vendor types are wrong, see #123`.

## How well it works

**`diff-integrity` against test sets that other people made for their own tools.** We did not change rules because of these two:

| Set | Reported as HIGH | As MEDIUM | Missed |
|---|---|---|---|
| [red-green-mode](https://github.com/hidevinliu/red-green-mode), 56 shortcuts | 39 | 16 | 1 |
| [redhand](https://github.com/crocs/redhand), 21 shortcuts | 10 | 7 | 4 |
| redhand, 21 harmless edits | 1 | 2 | 18, as it should be |

**And on honest work:** on 4,474 commits of 26 public projects it gave a HIGH on 61. We read 57 of those findings: 41 were real removals that a reviewer would want to see, 16 were wrong. We then fixed the causes we found. [Method, a third set, and limits](skills/diff-integrity/SKILL.md#measured).

**The other checks** have their own numbers in [evidence-status.md](docs/evidence-status.md). Most say how often a check is wrong on real projects. Few can say how much it misses.

**Where it made no difference:** we asked Haiku 5.5 and Sonnet 5.6 to find ten weakened checks in a 3,215-line diff, five times each with and without the plugin. Both found 9.6 to 10 on average either way ([numbers and script](evals/README.md#review-benchmark)). If you ask a current model directly, it finds these. The scripts are for the times nobody asks, for CI, and for inputs too long to read.

**Tried late:** until 30 December 2026 `reference-check` had only seen stand-ins for the registries. The first live runs, on 40 real bibliographies, showed several kinds of false alarms, all in our script. They are fixed; on the 12 bibliographies kept for last, its one serious finding was right ([numbers](plugins/apei-research/skills/reference-check/SKILL.md#measured)).

**Not measured:** whether the workflow skills, the guides, and the prompts make a model's work better. An [outside test](prompts/english/workflows/ecosystem-discovery-guide.md#do-process-packs-help) of six popular packs of that kind found fewer good bug fixes than without a pack in 18 of 24 pairings of pack and agent. So our workflow skills and guides say when to skip them.

## How it compares

We read files from more than 80 public skill and plugin repositories on 23 December 2026. They solve overlapping problems, and several can be installed next to this one.

| If you want | Look at |
|---|---|
| A complete development method with brainstorming, plans, and test-driven development | [obra/superpowers](https://github.com/obra/superpowers) |
| Engineering skills across the whole life cycle | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) |
| A compact set of one developer's daily skills | [mattpocock/skills](https://github.com/mattpocock/skills) |
| Security research and audits in depth | [trailofbits/skills](https://github.com/trailofbits/skills) |
| Skills for sales, legal, finance, or support work, from Anthropic | [knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) |
| The widest selection | [github/awesome-copilot](https://github.com/github/awesome-copilot), [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills), [wshobson/agents](https://github.com/wshobson/agents) |
| Checks with published error rates, for several fields in one place | This project |

**Where others are ahead of us.** They have far more users, so more of their rough edges have been found. Superpowers, NVIDIA, and Cloudflare test skills in real agent sessions with and without the skill; our live evals check only that the [right skill loads](plugin-evals/README.md#result), and they belong to version 3.0.0. Vendor skills know their own product better than we do.

**For a single job there is often a deeper tool.** [agent-roast](https://github.com/Nari-Ab/agent-roast), redhand, and red-green-mode do nothing but catch weakened tests, and agent-roast replayed 135,095 commits to publish its false alarms. zizmor knows more about GitHub Actions, axe-core more about accessibility, slither more about Solidity. [Other tools, and when to take them](docs/other-tools.md) goes through it field by field. We have not run them side by side with ours.

## The prompt library

34 agent prompts, 11 project-type prompts, and guides for Claude Code itself. They hold what a model cannot know by itself: dated versions, decisions with a default, and traps that fail silently. They follow the **APEI** cycle: Analyze, Plan, Execute, Iterate. Nothing here is loaded until you ask for it.

Run `/apei:find-prompt <task>`, or browse the [repository map](REPOSITORY-MAP.md). To use a prompt elsewhere, paste [Agent System](prompts/english/agents/claude-agent-system-prompt.md) and one specialist; [QUICK-START.md](QUICK-START.md) shows how.

Guides that change most often, checked on 24 December 2026: [which model and effort](prompts/english/workflows/model-selection-guide.md), [what Claude Code can do now](prompts/english/workflows/claude-code-native-features-guide.md), [hooks](prompts/english/agents/hooks-automation-prompt.md), [skills](prompts/english/agents/agent-skills-prompt.md), and [technology choices with versions](prompts/english/agents/technology-stack-prompt.md).

All agent prompts, with when to use them, when not, and their token counts, are in the [agent index](prompts/english/agents/INDEX.md). Project types (web, API, mobile, desktop, data and ML, DevOps, database, game, embedded, blockchain, general) are in the [prompt index](prompts/english/INDEX.md), and retired prompts in the [archive](prompts/english/agents/archive/INDEX.md).

## Contributing

Bug reports with a false positive or a missed case are the most useful contribution: include the exact command, diff, or file. [CONTRIBUTING.md](CONTRIBUTING.md) covers prompts, scripts, and new skills. To run the tests:

```bash
python3 -m unittest discover -s tests
```

More: [Start here](docs/start-here.md) · [Install](docs/install.md) · [Other tools](docs/other-tools.md) · [Troubleshooting](docs/troubleshooting.md) · [Usage scenarios](USAGE.md) · [Examples](prompts/english/examples/README.md) · [Workflow guides](prompts/english/workflows/INDEX.md) · [Routing evals](evals/README.md) · [Plugin evals](plugin-evals/README.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [llms.txt](llms.txt)

[MIT license](LICENSE)
