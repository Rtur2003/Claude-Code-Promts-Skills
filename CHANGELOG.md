# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [4.0.2] - 2026-12-30

### Fixed

- **The integrity gate could be off without a word on Windows.** It keeps compiled modules in a folder whose path holds the whole path of the plugin. Above 260 characters, for example with a long user name or a moved configuration folder, it stopped before it looked at anything.
- **The integrity gate no longer hides that it ran out of time.** It says so once, because silence reads as "nothing found". It now has 8 seconds in all instead of 3 for each step, and a git filter that hangs cannot hold it longer.
- **`reference-check` ran against the live registries for the first time**, on the bibliographies of 40 software papers. That showed what stubs could not:
  - A real DOI with angle brackets, such as `10.1175/1520-0469(1963)020<0130:DNF>2.0.CO;2`, was cut at the bracket and reported as not existing. So was a link written as `\href{...}{doi:...}`.
  - `\textit`, `\beta`, and other LaTeX commands were read as accents, which damaged the title.
  - An ISSN in the ISBN field, as Mendeley exports it, was reported as a wrong ISBN. It is now the LOW finding `issn-not-isbn`.
  - A chapter with the DOI or ISBN of its book was reported as another work. The chapter itself is now searched at Crossref.
  - Software at Zenodo, whose title there is `owner/repository: v1.2`, was reported as another work.
  - Groups of authors, and names that Crossref itself holds with lost letters, were reported as wrong authors.
  - arXiv needed 44 seconds for an answer and was given 30. It now gets 90, and a short server error is asked again.

### Changed

- `reuse-check` reads each source file twice instead of five times. A change with 300 new files took 5.8 seconds instead of 9.3 on a Windows computer with a virus scanner.

## [4.0.1] - 2026-12-26

### Fixed

- `mutation-check` crashed on Windows in projects with installed dependencies, such as `node_modules`, when the account may not create symbolic links. That is the default without Developer Mode.

## [4.0.0] - 2026-12-24

The library now covers whole fields, not only code review: nine new packs with 49 skills for testing, backend, web, infrastructure, data, office documents, research, building with Claude, and apps. It was built in two rounds. The second one started again from nothing: people-like walkthroughs in 19 roles, a hostile code review, a check of 454 written statements, and a new look at the competition. It led to 84 more changes, most of them in things the first round had just built.

### Breaking

- **The skills moved** from `.claude/skills/` to `skills/`, and the agents from `.claude/agents/` to `agents/`. Installed plugins notice nothing. Links to the old paths, and anything that called a script by its old path, need the new one. Other tools find `skills/` without a special option.
- **`.agents/skills/` is gone.** It held generated copies. Use [one of the installers](docs/install.md) instead.
- **`prompt-audit` is no longer part of the plugin.** It only serves contributors and stays in `.claude/skills/`.
- **Exit code 2 is stricter.** `diff-integrity` returns 2 instead of 0 when it compared nothing. `dependency-check` returns 2 when a changed manifest could not be read, `prove-done` when no test ran, `doc-link-audit` for a folder without Markdown, and `setup-audit` when there is no configuration.
- **External links moved.** `doc-link-audit --check-external` is now the separate script `request_links.py`, because only the reading part should run without a question.
- Abbreviated options such as `--form` for `--format` are no longer accepted.
- `skill-audit` and `capability-audit` return 1 only for HIGH findings; add `--strict` for MEDIUM. `doc-link-audit` reports orphan pages only with `--orphans`. The JSON of `setup-audit` uses `path` instead of `file` and `LOW` instead of `NOTE`.
- The plugin needs Claude Code 2.1.295, the first version in which a guard that cannot run blocks the call.
- Five archived prompts are gone; one of them told readers to run npm packages that do not exist. Five more files that only pointed elsewhere were deleted (`error-analysis`, `prompt-chaining`, `project-workflow`, `integration-guardian`, `claude-code-token-optimization`), and three examples were replaced. The [archive index](prompts/english/agents/archive/INDEX.md) says where each topic went.

### Added

- **Nine packs**, each a separate plugin: [`apei-quality`](plugins/apei-quality/README.md), [`apei-backend`](plugins/apei-backend/README.md), [`apei-web`](plugins/apei-web/README.md), [`apei-infra`](plugins/apei-infra/README.md), [`apei-data`](plugins/apei-data/README.md), [`apei-office`](plugins/apei-office/README.md), [`apei-research`](plugins/apei-research/README.md), [`apei-ai`](plugins/apei-ai/README.md), and [`apei-apps`](plugins/apei-apps/README.md). `apei-all` installs everything.
- **Slides, statistics, and subtitles**: `deck-check` finds contradicting figures, wrong totals, and notes that leave with a PowerPoint file. `stats-check` recalculates p-values and finds means that whole numbers cannot give. `caption-check` compares subtitles with their translation.
- **An integrity gate**: when Claude finishes, a hook runs `diff-integrity` on the change. By default it only tells you; `integrity_gate` can be `off`, `observe`, or `on`.
- **One set of options for all checks**: `--exclude`, `--limit`, and `--baseline` with `--write-baseline`, to adopt a check in an old project and see only what is new.
- **`--demo`** for `diff-integrity` and `workbook-check`, and **`--replay N`**, which shows what `diff-integrity` would have said about your last commits.
- `added-retry`: `diff-integrity` reports retries that a change adds to tests, which hide a failure as well as a skip does.
- **pre-commit hooks** for `diff-integrity`, the scan, and `dependency-check`.
- **Manifests for other tools**: Codex, Copilot CLI, Cursor, and the vendor-neutral Agent Plugins format, generated from one source.
- **Workflows**: `verify-findings`, `check-claims`, and `sweep-change`. Tested with stand-ins for the agents, not yet with real ones.
- **`research-verifier`**, an agent that checks a report against its sources, and an optional output style, `evidence`.
- **An optional hook that keeps secret files out of the conversation**, off by default.
- **The safety hooks also cover commands that a skill injects** (`PreSkillShellCommand`, Claude Code 2.1.332), `curl | bash`, folders below `/etc`, `/usr`, and `/var/lib`, `xargs rm`, data-loss flags of database tools, contract broadcasts, and flash erasing.
- **The Action** can run eight checks, marks lines in the pull request, writes SARIF, and accepts private package names.
- `dependency-check` reads Go, Ruby, PHP, .NET, Dart, Elixir, and Java projects, and can ask osv.dev about known vulnerabilities (`--osv`).
- `diff-integrity` finds hidden errors, protections that were switched off, tests renamed so that nobody runs them, and CI pipes that swallow the exit code, and knows eight more test frameworks.
- `capability-audit` checks a local folder and can lock a plugin's content, to show what an update changed.
- `document-diff` says which party a duty moved to and reads German contracts; `document-check` and `document-diff` read PDF files when `pdftotext` is installed.
- `claude-api-scan` reads Rust, Go, Java, Kotlin, C#, Ruby, PHP, and curl. `enforce-rules --emit` prints a ready hook, permission rule, or linter setting. `reuse-check --compare` compares two services.
- `migration-check` explains how to split a change into releases without downtime.
- **Documentation**: [other tools](docs/other-tools.md) that go deeper than ours, field by field, a dated page on e-invoicing duties, [start here](docs/start-here.md), [install](docs/install.md), [troubleshooting](docs/troubleshooting.md), [what was measured](docs/evidence-status.md), and [context cost](docs/context-cost.md) with a budget that CI enforces.

### Changed

- **The prompt library is about half as long.** Generic checklists, empty templates, and invented results are gone. Version tables, decisions, and silent traps stayed and were checked on 24 December 2026.
- **`diff-integrity` compares each removed assertion with the one that replaced it.** An exact value that became "greater than zero" is a finding now, and an unrelated new test no longer hides a deletion. On a test set by another author, which we used for tuning, the shortcuts it missed fell from 54 to 2 of 181, and serious false alarms from 26 to 2 of 168. Two sets that were never used for tuning are in the README.
- Checks print the summary first and at most ten findings per rule; `--limit 0` shows all.
- `--base` ends with 0 when nothing in the change concerns the check, in every skill. It was 2 in seven of them.
- A script that crashes ends with 2, never with 1, which means "finding".
- Skill descriptions now say what a skill does and when to use it, as Anthropic's guidance asks. `skill-audit` accepts and expects that form.
- Code that several checks need lives in `shared/` and is copied into each skill by `tools/sync_shared.py`.

### Fixed

- `mutation-check` could write through a symbolic link into real files.
- A `-diff` line in `.gitattributes`, or `diff.noprefix` in a personal git configuration, made several checks report a clean result. File names with quotes and renamed files were handled wrongly.
- Credentials found in a file were printed in full by four scripts, in CI also into the public log. They are masked now, and so are control characters and workflow commands.
- `test-first` called a test without an assertion proven. Five skills recognized "no test ran" in five different ways; now they share one.
- `capability-audit` took a local path for a GitHub repository and sent parts of it to GitHub.
- `reference-check` passed entries that it had never looked up. `document-diff` said "no change in parties" when a party had lost a right. `solidity-check` took any use of `msg.sender` for an access check. `privacy-check`, `container-check`, and the credential hook missed common names and database addresses.
- Endless output filled the memory, and a stopped script left its command running.
- The guards let a delete of the whole project pass when the path was absolute. On Windows without Git Bash they blocked every command; a smaller guard now takes over.
- `dependency-check` said that compromised releases, such as chalk 5.6.1, were never published. It sent internal package names to PyPI when a project uses its own index. It reported success for projects whose manifest it cannot read.
- `prove-done` counted "no tests ran" as a pass, reported a passing check as timed out when a server kept running, and missed `npm test; ls`. It found no checks in most monorepos.
- `doc-link-audit` reported valid Markdown as broken links, and a folder that does not exist as clean.
- `diff-integrity` was silent after the work had been committed, and about tests in languages it does not know.
- `setup-audit` missed passwords inside permission rules, and matchers such as `bash` that never match.
- The proof gate accepted "nothing left unverified" as an admission, and an empty success from a command that had moved to the background.
- The credential hook knew few key formats and became slow on large files.
- `changelog-from-commits` dropped the sentence that explains a breaking change.
- `capability-audit` stopped at GitHub's rate limit and still returned 0.
- The Action ignored `exclude` in the package check.
- Prompt samples that were wrong: an hourly pipeline that overwrote its own day, a circuit breaker that opened on 404, a firmware update that could not boot, test data leaking into training, and others.
- The README said that no compared project checks for weakened tests. That was wrong.

## [3.0.0] - 2026-12-22

The plugin now checks AI-written work instead of only describing how to. It also has a new name, because Claude Code reserves the old one.

### Breaking

- **The plugin is now called `apei`.** `claude plugin validate` rejects names that start with `claude-`, so 2.x failed its own CI step. The marketplace maps the old name to the new one through `renames`. If the old name is still listed after an update, run `/plugin install apei@claude-code-prompts`. Skills are now called as `/apei:<skill>`.
- `CLAUDE.md` imports `AGENTS.md`. The two had become separate copies of the same text.

### Added

- **`diff-integrity`**: reads a diff and reports skipped tests, removed or empty assertions, silenced linters, lowered thresholds, and CI steps that can no longer fail. An accepted exception needs a written reason.
  It was measured on 267 commits it had not been tuned on; the result and its limits are in the skill.
- **`dependency-check`**: looks names up on npm, PyPI, and crates.io, and reports packages or versions that do not exist, typos of popular names, very new or deprecated packages, and install scripts. A failed lookup counts as unknown, never as clean.
- **`setup-audit`**: finds hooks that cannot fire, stale commands in `CLAUDE.md`, risky permissions, literal credentials, and estimates what the setup costs in context.
- **`prove-done`**: finds the project's own checks, runs them without pipes, and prints real exit codes with a fingerprint of the working tree.
- **`plan-work`** and **`root-cause`**: short workflow skills in which every step names its proof.
- **`test-first`**: a test-driven workflow with a script that runs the new tests against the old code in a temporary git worktree, and reports tests that pass without the change.
- **`handoff`**: writes a note for the next session with the repository state from git, and later lists what has changed since.
- **Review agents**: `diff-reviewer`, `claim-verifier`, and `security-reviewer`.
- **Proof gate**: an optional hook that sends Claude back once when code changed and no passing check covers it. Off by default.
- **GitHub Action** (`action.yml`): runs `diff-integrity` and `dependency-check` on any pull request.
- **Tests** for every script and hook, run on Linux, macOS, and Windows, plus tests that keep the catalogs, versions, and skill copies in agreement.
- **Live evals with published results**: every skill now has a case in `plugin-evals/` that should load it, and three ordinary requests must load none. `run_routing_eval.py --claude` runs the routing check through a signed-in Claude Code, without an API key.
- **`evals/run_review_benchmark.py`**: compares a model's review of a large diff with and without the plugin. It found no measurable difference, and `evals/README.md` says so.
- `SECURITY.md`: hook limits, everything that uses the network, and how to report a problem.
- `.agents/skills/sync.py`: generates the copies for other agent hosts, which had drifted from their sources.

### Fixed

- **Both safety hooks did nothing without `jq`.** They exited with code 127, which Claude Code treats as a non-blocking error. They now need only bash and awk, and a guard that cannot run blocks the call (`onFailure: "block"`, Claude Code 2.1.295 or later).
- The command guard missed `rm -r -f /`, `rm --recursive --force ~`, `rm -rf "$HOME"`, `git push origin main --force`, and `git push origin +main`, and it wrongly blocked `rm -rf /tmp/build`, `--force-with-lease`, and commit messages that mention a command. It now parses the command, sees through `sudo`, `bash -c`, and `$(...)`, covers PowerShell, and asks instead of denying when an action is hard to undo but may be intended.
- The credential guard missed current Anthropic, OpenAI project, fine-grained GitHub, Slack, Stripe, Google, and GitLab keys. It now also allows an edit that removes a key.
- `deterministic-checks` skipped files with a space in the name, so a key in one was reported as clean. It no longer prints the credential it finds.
- `prompt-audit .` reported "clean" without reading a file, and reported archived prompts on Windows.
- `skill-audit` read the "then" in "authentication" as workflow language, could not read multi-line descriptions, and reported "clean" when it found no skill.
- `changelog-from-commits` needed bash 4, so it failed on macOS. It also left out the first commit of a repository without tags, and reported an unknown ref as an empty range.
- `doc-link-audit` accepted anchors to comments inside code blocks, and did not know GitHub's numbering of repeated headings.
- The routing check covered 22 of 48 routes and never compared its cases with the routing table. It now does both.
- `find-prompt` pointed to a command that does not exist.
- Prompts, guides, and examples were checked against current documentation: models and prices, retired model IDs, hook behavior, plugin rules, framework versions, and many code samples. Notable sample fixes: SQL injection in a pagination example, a test setup that could truncate the wrong database, access-control gaps in API examples, and hook recipes that relied on a substitution Claude Code does not perform.

### Previously unreleased

- `prompt-audit` skill and its CI job.
- Conflict markers inside fenced code blocks are no longer reported.

## [2.2.0] - 2026-09-22

Adds evidence-driven research and pre-install capability inspection without expanding the default context for unrelated coding tasks.

### Added

- **Evidence-Driven Research prompt** — a cross-domain SOURCE protocol for consequential research, product/service comparisons, primary-source triangulation, adversarial checks, and explicit uncertainty.
- **Capability Ecosystem Discovery guide** — a popularity-resistant search order, weighted scorecard, small-project research seeds, and installation gate for skills, plugins, MCP servers, and agent toolkits.
- **`capability-audit` skill** — a dependency-free, read-only GitHub API inspector that reports maintenance, license, plugin/marketplace manifests, skills, MCP, hooks, executables, tests, CI, security-policy signals, and high-risk text patterns without cloning or executing candidate code.
- **Marketplace catalog** — `.claude-plugin/marketplace.json` exposes the repository-root plugin with `source: "."`.
- **Native plugin eval suite** — `plugin-evals/` tests positive and negative skill-trigger behavior through `claude plugin eval`; the existing zero-cost static routing suite remains the default CI gate.

### Changed

- Expanded the `find-prompt` router and deterministic routing cases from 20 to 22 cases.
- Updated MCP guidance to distinguish the official registry from security review and to state that MCP reference servers are educational examples, not automatic production recommendations.
- Added current native plugin-eval guidance and repository-root marketplace behavior to the plugin prompt.
- Repaired `AGENTS.md` paths and names so non-Claude agents resolve the actual Claude-focused library instead of nonexistent `.Codex/` files; `.agents/skills/find-prompt` now delegates to one canonical routing table.
- Updated README, repository map, indexes, `llms.txt`, project instructions, and plugin metadata for the new prompt, guide, skill, marketplace, and eval suite.

## [2.1.0] - 2026-09-05

Closes gaps identified by an external technical audit (composition-rule contradiction, no conflict policy, no installable packaging) and, separately, closes a gap found through primary research into competing skill libraries: every well-regarded competitor (anthropics/skills, obra/superpowers, wshobson/agents) ships *guidance* skills, and none ship well-tested *deterministic-validation* skills — scripts that produce a ground-truth answer at zero model cost. This library now ships four of the latter, tested against real input including this repo's own history and files, plus the Skill Discovery Optimization methodology (verified against a real, well-regarded production skill) that this library's own skill-authoring prompt was missing.

Every audit claim and every competitor comparison was checked against actual file contents / real primary sources before acting — most of the external audit's other findings (progressive disclosure, subagent model, hook coverage, model currency) were already correct in 2.0.0 and needed no change.

### Added

- **Four deterministic-validation skills** (`.claude/skills/`), each a real tested script, not a prompt describing one:
  - `deterministic-checks` — scans for conflict markers, live-looking credentials, debug leftovers, untracked TODOs, oversized files. Zero model cost.
  - `changelog-from-commits` — parses Conventional Commits into a categorized changelog with breaking-change detection. Tested against this repo's own commit history.
  - `doc-link-audit` — checks internal Markdown links, heading anchors (replicates GitHub's exact slug algorithm, including the double-hyphen case an em-dash produces), and orphan pages. Found and fixed a fenced-code-block boundary bug in its own first draft (adjacent untagged code blocks paired incorrectly) by testing against this repo's real files, which cut its false-positive rate on this repo from 49 findings to 0.
  - `skill-audit` — checks a skills directory for frontmatter validity, Skill Discovery Optimization description quality, body size, and cross-scope name collisions. Found and fixed a real SDO violation in this repo's own `find-prompt` skill description (led with a workflow summary instead of a trigger condition) via dogfooding.
- **Skill Discovery Optimization section** (`agents/agent-skills-prompt.md#skill-discovery-optimization-sdo`) — the description-writing methodology from primary research into a well-regarded production skill library: description states triggering conditions only, never a workflow summary (a description that summarizes process has been observed to make the model act on the summary instead of reading the actual — longer, more correct — body).
- **Composition Tiers** (`workflows/prompt-selector-guide.md`) — replaces the self-contradictory "add exactly one specialist" rule (which the README and INDEX both violated with documented two-specialist combos) with an explicit Tier 0–3 budget: Agent System alone, +1 specialist (default), +2 specialists (stated reason required), or Multi-Agent Orchestration for isolation/review work.
- **Conflict Precedence** (`workflows/prompt-selector-guide.md#conflict-precedence`, mirrored in `agents/claude-agent-system-prompt.md`) — a five-level order (Safety boundary > Security guardrail > Explicit user constraint > Task specialist > Style/optimization) for when loaded prompts disagree, with a worked example (Debugging vs. Security over environment-variable inspection).
- **Installable plugin packaging** (`.claude-plugin/plugin.json`) — the repo now loads with `claude --plugin-dir` and passes `claude plugin validate`. The manifest's `skills` field points at the existing `.claude/skills/` directory rather than duplicating it, so the zero-config "clone and `/find-prompt` just works" path is unaffected.
- **Working hook scripts** (`hooks/hooks.json`, `hooks/scripts/block-destructive-commands.sh`, `hooks/scripts/block-secret-writes.sh`) — the "Block dangerous bash" and "Secret scanner" recipes in `hooks-automation-prompt.md` now link to real, tested `PreToolUse` scripts instead of describing the pattern only. Regex logic verified against 15 and 9 test cases respectively (destructive-command matcher, credential-pattern matcher).
- **`jq` dependency note** in `hooks-automation-prompt.md` — the hook recipes assume `jq` for stdin JSON parsing; it is not present on a bare Windows/Git Bash install, now called out explicitly.
- **CI** (`.github/workflows/quality-gate.yml`) — every PR against `main` now runs markdownlint, the doc-link audit, the skill audit, deterministic-checks, `claude plugin validate`, and the routing eval automatically. Before this, every one of those checks required a human to remember to run it by hand.
- **Routing eval** (`evals/`) — 20 realistic test cases covering most `find-prompt` routing-table rows, run in two tiers: a static check (every case's target file actually exists — catches a renamed/archived prompt whose routing-table entry wasn't updated) that runs in CI unconditionally, and a live check (a real `claude-haiku-4-5` call verifies the model actually picks the expected file) that runs in CI only when an `ANTHROPIC_API_KEY` secret is configured. Verified the static tier actually catches a broken reference by deliberately breaking one test case, confirming the failure, then reverting.

### Fixed

- `doc-link-audit/scripts/check_links.py` — the `--exclude` pattern was compared against a Windows-style backslash path while patterns are written with forward slashes, so no exclude pattern ever matched on Windows. Normalizes the path before matching. Found via dogfooding: excluding this repo's own intentional compatibility-stub orphan pages silently failed to take effect.

### Changed

- `README.md`, `prompts/english/INDEX.md`, `prompts/english/agents/INDEX.md`, `.claude/skills/find-prompt/SKILL.md` — every "add one specialist" / "at most one specialist" line updated to reference the tier model instead of contradicting the documented two-specialist combinations.
- `.claude/skills/find-prompt/SKILL.md` — description rewritten to lead with the trigger condition instead of a workflow summary (SDO fix, found by `skill-audit`).
- `agents/claude-code-plugins-prompt.md` — added a worked-example section pointing at this repo's own manifest and hook wiring.
- `CLAUDE.md` — "pure Markdown, no code" project description updated to reflect the bundled skill/hook scripts; added a "Bundled skills and scripts" section with the testing standard new scripts must meet.

## [2.0.0] - 2026-09-02

Major modernization for the September 2026 Claude Code and AI ecosystem, plus a repo-wide framework refresh and a task-routing navigation layer.

### Added — Claude Code coverage

- **Agent Skills prompt** (`agents/agent-skills-prompt.md`) — `SKILL.md` frontmatter, progressive disclosure, `context: fork`, dynamic context injection, string substitutions, skill vs command vs subagent, evals with `skill-creator`.
- **MCP Integration prompt** (`agents/mcp-integration-prompt.md`) — `claude mcp add` transports, scopes and `.mcp.json`, OAuth, `headersHelper`, tool search, `@`-mentioned resources, MCP prompts as commands, output limits, prompt-injection and tool-poisoning containment.
- **Claude Code Plugins prompt** (`agents/claude-code-plugins-prompt.md`) — `plugin.json` manifest, bundled components (skills/agents/hooks/MCP/LSP/monitors/bin/settings), `--plugin-dir` testing, `marketplace.json`, official vs community marketplaces, `claude plugin validate`.
- **Hooks & Automation prompt** (`agents/hooks-automation-prompt.md`) — the full current hook event list (~25 events), five handler types, `settings.json` schema with `matcher` and `if:`, JSON decision output, guardrails-in-hooks principle.
- **Model Selection Guide** (`workflows/model-selection-guide.md`) — Opus 5 / Sonnet 5 / Haiku 4.5 / Fable 5.1 lineup, effort levels, `ultrathink` / `ultracode`, fast mode, advisor, retired-model list, API behavior changes.
- **Native Features Guide** (`workflows/claude-code-native-features-guide.md`) — plan mode, permission modes, sandboxing, checkpoints/`/rewind`, context management, background tasks, headless mode, session continuity, output styles, statusline, surfaces, the current command surface.
- **Agent SDK Guide** (`workflows/agent-sdk-guide.md`) — `@anthropic-ai/claude-agent-sdk` / `claude-agent-sdk`, `query()`, options, `.claude/` config loading, deployment; Agent SDK vs CLI vs Client SDK vs Managed Agents.
- **Workflows index** (`workflows/INDEX.md`) — the previously-missing catalog for the workflows folder, with a task router.

### Changed — rewrites

- **Multi-Agent Orchestration prompt** — rewritten around native subagents (`.claude/agents/*.md`), dynamic workflows (`ultracode`, `/deep-research`), `/batch`, forks, adversarial review, and cross-session messaging. The prior version described only human-driven parallel sessions.
- **Claude Code Thinking & Planning prompt** (was "Mode Transitions") — reframed around adaptive thinking, effort levels, `ultrathink`, `ultracode`, and plan mode. Removed the inaccurate "COMPACT/NORMAL/THINK/ULTRATHINK modes" model and the invented `/bug` `/test` `/review` `/commit` commands.
- **Claude Code Workflow prompt** — corrected `settings.json` schema (`settings.local.json`, `permissions.ask`, `model`, `env`, `statusLine`, `outputStyle`, `enabledPlugins`), the hooks section (correct shape, delegated to the hooks prompt), the MCP section (`.mcp.json`, delegated), and custom commands (skills-merged model, real frontmatter). Added `@imports`, `.claude/rules/` with `paths:`, and auto memory.
- **AI & LLM Integration prompt** — replaced "200K context" with the current 1M-context guidance; updated the provider matrix and every model ID (`gpt-4o*` -> current Claude models); added adaptive thinking, effort, prompt-cache depth, the `refusal` stop reason, and structured outputs.
- **Repo-wide framework refresh** — every project-type and specialist prompt updated to current stable versions (React 19, Next.js 16, Tailwind v4, Node 24 LTS, TypeScript 5.x, Kubernetes + Gateway API, OpenTofu, PostgreSQL 17, Swift 6, Kotlin Multiplatform, Compose, Unity 6, Godot 4, Rust Embassy, Solidity 0.8, Playwright, Vitest, OpenTelemetry, and more). Removed all "(2024/2025)" framing.

### Changed — navigation

- **Task-routing layer** — `llms.txt` rebuilt as a "task -> file" router; `prompts/english/INDEX.md` gained a task router at the top; `REPOSITORY-MAP.md` promoted to the canonical 30-second orientation; every new and rewritten file opens with a "Use this when" line and a "Skip to" anchor list.
- **README** — added the Modern Claude Code Stack section, the Common Combinations table (previously referenced by the changelog but missing), and token counts; portfolio table updated.
- **Agent catalog** (`agents/INDEX.md`) — split into "Claude Code operation" and "Development specialists", added token-count column and a task router.

### Added — second research pass

- **Reference Resources guide** (`workflows/reference-resources.md`) — the Anthropic canon this library paraphrases (docs, best-practices, Building Effective Agents, the context-engineering blog trilogy, cookbook, courses), `AGENTS.md` cross-tool interop (how to make one config serve Claude Code + Cursor + Codex + Aider), community catalogs, and where each adjacent coding agent still wins.
- **Hidden Gems section** in `technology-stack-prompt.md` — 25 narrowly-focused tools that beat the mainstream default at one job (oxlint, knip, ty, pgroll, atlas, dagger, mise, dspy, instructor, valibot, arktype, unocss, testcontainers, the Rust CLI set, …), each with a maturity flag; alpha tools marked not-for-production.
- **Community-favorite MCP servers** in `mcp-integration-prompt.md` — Serena (semantic code / LSP-over-MCP), Sequential Thinking, Memory; plus the official code-intelligence LSP plugins.
- **Community hook recipes** in `hooks-automation-prompt.md` — cost tracker, secret scanner, issue-ID linker, PR-description generator, sub-agent ROI, long-task notifier.
- **Five composable patterns + challenge-and-converge** in `multi-agent-orchestration-prompt.md` (from Anthropic's Building Effective Agents), plus the 12-factor principle (blend deterministic code with strategic LLM decisions).
- **Cost control section** in `claude-code-native-features-guide.md` — the runaway-loop problem and its guardrails.
- Niche tools folded into the web / API / database / data-science / devops / general-software project-type prompts and the DX and testing agent prompts.

### Changed — second research pass

- CLAUDE.md size guidance reconciled to the **100–400 line** community consensus (was "under 200"), across `claude-code-workflow-prompt.md`, `monorepo-complex-projects-prompt.md`, and the setup guide; framed as "commit it, review in PRs, decision-changing rules only".
- `agent-skills-prompt.md` — added the reference/Knowledge vs task/Playbook split and the "under ~2,000 tokens, specific and opinionated" rule.
- `prompt-review-checklist.md` — updated to match the actual repo template (Use-this-when header, `## Phase N:` sections, a Currency check); CONTRIBUTING gained a Currency Rule.
- Verified against multiple primary sources: MCP spec `2026-07-28` (current), Next.js 16 (stable GA), Sonnet 5 `$2/$10` permanent, `budget_tokens` removed (400), `ultrathink` the only recognized keyword.
- `best-practices-customization-guide.md` — added a "Working with Claude Code effectively" section (verification loops, explore-plan-code, adversarial review, context discipline).

### Note on versioning

The library carried no cut version since `1.0.0` (2024-01-01); all interim work sat under `[Unreleased]`. This release cuts `2.0.0` for the ecosystem modernization. Earlier `[Unreleased]` entries are retained below for history.

## [Unreleased]

### Added
- **Repository map** — Added `REPOSITORY-MAP.md` as a one-file navigation layer to reduce full-file scanning and speed prompt/library discovery
- **Craft-quality web standards** — Added non-generic UI quality checklist, interaction-state completeness checks, and Cloudflare Wrangler deployment guidance to web-focused prompts
- **Cloudflare CI/CD pattern** — Added Wrangler-native GitHub Actions deployment pattern and operational checklist to DevOps prompt
- **No-blind-defaults ML policy** — Added explicit baseline/challenger and hyperparameter-justification requirements for data science workflows
- **Prompt review checklist workflow** — Added `prompts/english/workflows/prompt-review-checklist.md` with measurable checks for `Role / Protocol / Phases / Remember` and no-vague-advice enforcement
- **Task-to-outcome scenario example pack** — Added `prompts/english/examples/task-outcome-scenarios-example.md` with explicit `Input Task`, `Expected Output Format`, and `Success Criteria` templates for bug fix, refactor, security review, and migration
- **LLM-friendly repository index** — Added root `llms.txt` with concise start points, core prompt, governance files, key specialist prompts, and archive index
- **Prompt archive index** — Added `prompts/english/agents/archive/INDEX.md` with keep/merge/archive classification and rationale
- **Portfolio Maintenance Guide** — Added `prompts/english/workflows/portfolio-maintenance-guide.md` with monthly + quarterly governance cadence
- **Compatibility stubs for archived prompts** — Added deprecation redirect files for archived prompt paths
- **Repository markdownlint baseline config** — Added `.markdownlint-cli2.jsonc` aligned with current repository Markdown conventions to reduce noisy lint failures on dense prompt docs

### Changed
- **Capability-aware agent guidance** — Updated core prompts and top-level docs with map-first discovery, skills/MCP/web-assisted execution, batched validation flow, and stricter low-noise comment discipline
- **Anti-dogma decision quality** — Strengthened foundation/system and technology-selection prompts with evidence-first choices, bounded risk-taking, and context-driven default handling
- **Single-source prompt selection** — Simplified `prompts/english/workflows/prompt-selector-guide.md` as the canonical decision tree and linked it from README, indexes, and quick-start
- **Quick-start onboarding** — Updated `QUICK-START.md` with a 30-second copy-paste setup and three scenario flows (general, debugging, security)
- **Contribution validation policy** — Converted PR validation guidance in `CONTRIBUTING.md` into a required checklist with link checks, markdown lint, and README/INDEX/llms consistency checks
- **Portfolio governance rigor** — Strengthened `prompts/english/workflows/portfolio-maintenance-guide.md` with forced keep/merge/archive decisions and a concise rationale log template
- **Primary documentation navigation** — Added `llms.txt` links in README and QUICK-START for faster agent/document discovery
- **Internal example link hygiene** — Replaced non-existent markdown links in prompt examples with explicit example-path code literals to avoid broken internal references
- **Contribution guidance for example paths** — Added a checklist rule in `CONTRIBUTING.md` to keep hypothetical paths as code literals instead of Markdown links
- **Contribution checklist** — Added `llms.txt` maintenance check when core navigation or prompt structure changes
- **Outcome-first repository structure** — Reworked README, QUICK-START, USAGE, and prompt indexes around “Agent System first + one specialist” selection
- **Agent catalog model** — Split active catalog from archived prompts and removed archived prompts from active listings
- **Contribution quality gates** — Added no-vague-advice rule and archive workflow to CONTRIBUTING and CLAUDE guidance
- **Core docs code fences** — Added explicit `text` language tags to unlabeled fenced blocks in README and QUICK-START
- **Lint compatibility tuning** — Adjusted markdownlint baseline for intentional prompt-document patterns (collapsible HTML sections and Makefile tabs in code blocks)
- **Prompt formatting cleanup** — Fixed heading style issues in `general-software-development-prompt.md` (`Arrange-Act-Assert` heading and `C#` heading rendering)

### Removed
- **Five prompts from active catalog** — Error Analysis, Project Workflow, Integration Guardian, Claude Code Token Optimization, and Prompt Chaining moved to archive

### Added
- **Database Design & Optimization prompt** — QUERY protocol for schema design, normalization decisions, composite indexing strategy, EXPLAIN ANALYZE workflow, N+1 detection, connection pooling, zero-downtime migration patterns, and performance monitoring queries
- **UI/UX & Design Systems prompt** — DESIGN protocol for design token hierarchy (global → alias → component), variant-driven components (CVA), compound component pattern, accessibility by default (WCAG 2.2), responsive patterns, Storybook documentation, theme system with dark mode, and visual regression testing
- **Testing Strategies example** — Legacy Express API walkthrough: 0% → 84% coverage with Vitest, test factories, database isolation, integration tests with supertest, concurrent race condition testing, CI pipeline with coverage gates
- **Migration & Upgrade example** — Express.js → NestJS zero-downtime migration using Strangler Fig pattern, reverse proxy routing, comparison testing, auth guard migration (fixing silent token passthrough bug), DTOs with class-validator
- **Error Handling & Resilience prompt** — RESILIENCE protocol for circuit breakers, retry with exponential backoff, bulkhead isolation, timeout patterns, graceful degradation strategies, Result pattern, structured error logging, and error taxonomy
- **Developer Experience & Tooling prompt** — DX protocol for ESLint/Prettier/Ruff configuration, Git hooks (Husky + lint-staged), VS Code shared settings, Makefile automation, onboarding checklists, CI/CD DX integration, and DX metrics scoring
- **Performance Optimization example** — E-commerce API optimization walkthrough demonstrating DB profiling with EXPLAIN ANALYZE, composite indexing, N+1 elimination with LATERAL JOIN, Redis caching with stale-while-revalidate, and cursor-based pagination (3.5s → 3ms)
- **Best Practices & Customization Guide** — Prompt composition patterns (single, base+specialist, layered, monorepo), team customization templates, token budget optimization, effectiveness metrics, language-specific customizations (TypeScript, Python, Go, Rust), troubleshooting guide for prompt issues
- **Multi-Agent Orchestration prompt** — ORCHESTRATE protocol for coordinating multiple Claude Code sessions, agent specialization, shared state management, conflict resolution, and parallel execution patterns (Hub & Spoke, Pipeline, Swarm, Review Loop topologies)
- **Monorepo & Complex Projects prompt** — SCALE protocol for Turborepo/Nx/pnpm workspaces, hierarchical CLAUDE.md strategies, cross-package dependency management, microservices architecture, and CI/CD optimization for multi-package builds
- **Claude Code Setup Guide** — Complete guide for `.claude/` directory structure, `settings.json` specification, custom slash commands (`.claude/commands/`), CLAUDE.md hierarchy design, prompt placement strategies (single prompt, custom commands, layered, team shared), multi-prompt composition patterns, conflict matrix, real-world setup examples (solo dev, team of 5, enterprise monorepo)

### Enhanced
- **README.md** — Added new prompts to catalog, expanded Common Combinations table with database, design system, error handling, DX, and resilience entries, updated repository structure counts
- **QUICK-START.md** — Added database optimization, UI/UX design systems, error handling, developer experience prompts to selector
- **USAGE.md** — Added database optimization, design system, error handling and developer experience scenarios
- **Agent Index** — Updated catalog to 34 prompts with database and UI/UX entries
- **Prompt Index** — Added all new prompts and examples to catalog
- **Examples README** — Added testing strategies and migration examples
- **CONTRIBUTING.md** — Updated file counts to reflect current repository state
- **CLAUDE.md** — Updated repository structure counts

### Changed
- Agent prompt count: 30 → 34
- Workflow guide count: 4 → 5
- Example count: 7 → 10
- Total prompt files: 41 → 48

---

### Added
- **API Design & GraphQL prompt** — SCHEMA protocol for schema-first design, DataLoader, caching, contract testing
- **Cloud & Infrastructure prompt** — CLOUD protocol for IaC, multi-region, K8s, cost optimization
- **Data Engineering prompt** — PIPELINE protocol for dbt, streaming, data quality, Apache Airflow
- **Compliance & Governance prompt** — GOVERN protocol for GDPR, HIPAA, SOC 2, PCI DSS, STRIDE threat modeling
- **Debugging & Troubleshooting prompt** — DEBUG protocol for production debugging, profiling, incident response
- **Blockchain & Web3 project-type prompt** — Solidity, Rust, Foundry, smart contract security, gas optimization
- **Desktop Application project-type prompt** — Tauri, Electron, Qt, native integration, auto-update
- **Cloud Infrastructure example** — Terraform + K8s on AWS real-world deployment walkthrough
- **AI Agent example** — Building an AI-powered code review agent with Claude API
- **Troubleshooting Guide** — Systematic issue diagnosis decision flowchart with common patterns
- Accessibility Audit prompt — ACCESS protocol for WCAG 2.2 compliance testing
- Migration & Upgrade prompt — MIGRATE protocol for framework, database, and dependency migrations
- Monitoring & Observability prompt — OBSERVE protocol for logs, metrics, traces, and alerting
- AI & LLM Integration prompt — AUGMENT protocol for RAG, vector DBs, AI agents, and safety
- Game Development prompt — Unity, Unreal, Godot, ECS, multiplayer patterns
- Embedded Systems & IoT prompt — C, C++, Rust, FreeRTOS, MQTT, TinyML, safety-critical
- Full-Stack App example — Next.js + tRPC + Prisma end-to-end walkthrough
- Security Audit example — Node.js/Express vulnerability assessment walkthrough
- Refactoring example — Legacy code improvement with before/after metrics
- Prompt Selector Guide — Interactive decision tree for choosing the right prompt combination
- CLAUDE.md — AI agent configuration for working on this repository
- LICENSE file (MIT)
- CHANGELOG.md for version tracking

### Enhanced
- **Security Audit prompt** — Added cloud security assessment, supply chain security, zero trust architecture
- **Architecture Patterns prompt** — Added serverless architecture, event sourcing deep dive, saga pattern, data consistency patterns
- **Testing Strategies prompt** — Added contract testing (Pact), property-based testing (Hypothesis, fast-check), chaos testing, anti-patterns table
- **Performance Optimization prompt** — Added GraphQL N+1 prevention, memory profiling (Node.js + Python), CDN/edge optimization, Cloudflare Workers
- **Full-Stack Development prompt** — Added WebSocket/SSE real-time patterns, Socket.io integration, BullMQ background jobs
- **API Development prompt** — Added idempotency keys, cursor-based pagination, webhook delivery with retries
- **Data Science & ML prompt** — Added MLOps section with model monitoring (drift detection), SHAP/LIME explainability, MLflow experiment tracking, model registry
- **Web Development prompt** — Added SEO/meta tags (Open Graph, JSON-LD), font optimization (preload, swap), image optimization (WebP, lazy loading), accessibility quick wins

### Changed
- Updated README.md with all new prompts, expanded combinations table (36 combinations), updated architecture section
- Updated QUICK-START.md with all new prompts and resources
- Updated USAGE.md with new scenarios for all new prompts
- Updated CONTRIBUTING.md with new file counts and contribution types
- Updated all INDEX.md files with new prompt entries and expanded feature matrix
- Made repository fully English-only and global
- Expanded feature matrix to include Blockchain and Desktop columns
- Agent prompt count: 23 → 28
- Project type prompt count: 9 → 11
- Example count: 5 → 7
- Workflow guide count: 2 → 3
- Total prompt files: 32 → 39

### Removed
- Turkish translations directory (repository is now English-only for global accessibility)
- Language support section from README.md
- Language-specific references from all documentation

## [1.0.0] - 2024-01-01

### Added
- Initial release with 19 English agent prompts
- Foundation prompt for interactive sessions
- 7 project-type prompts (Web, API, Data Science, Mobile, DevOps, Database, General)
- APEI methodology (Analyze → Plan → Execute → Iterate)
- Examples: REST API and Debugging walkthroughs
- Workflow guide: Iterative Development Guide
- Documentation: README, QUICK-START, USAGE, CONTRIBUTING
