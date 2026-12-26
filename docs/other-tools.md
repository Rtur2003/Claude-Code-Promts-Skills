# Other tools, and when to take them instead

Our checks are quick, run without a server, and explain what they found. For many jobs a specialized tool goes deeper, and some fields we do not cover at all. This page names them.

How we compared: on 24 December 2026 we opened the README or documentation of every project below, and ran **our** scripts on the examples of some of them. We did not run theirs. Numbers are the authors' own. Read what a tool does before you install it; `/apei:capability-audit owner/repo` helps with that.

## Tools that go deeper than ours

### Checking an agent's work (`apei`)

| When | Take |
|---|---|
| The check for weakened tests should run by itself each time an agent stops | [agent-roast](https://github.com/Nari-Ab/agent-roast) (agent hook, Git hook, pull requests; its authors replayed 135,095 commits and publish the false alarms), [redhand](https://github.com/crocs/redhand), or [red-green-mode](https://github.com/hidevinliu/red-green-mode) (also re-runs your verifier and can check that a fix is not only for the tested input) |
| You use several coding agents and want one guard against destructive commands | [dcg](https://github.com/Dicklesworthstone/destructive_command_guard) or [cc-safety-net](https://github.com/kenryu42/cc-safety-net). Both cover more tools than our hooks, which work in Claude Code only |
| You want editor support and automatic fixes for `CLAUDE.md`, skills, and hooks | [agnix](https://github.com/agent-sh/agnix) |
| Every install should be stopped if the package is known malware | [foster](https://github.com/foster-oss/foster) asks the OSV malware data before the install runs |

### Tests and code quality (`apei-quality`)

| When | Take |
|---|---|
| Mutation tests for the whole code base, in parallel | [StrykerJS](https://github.com/stryker-mutator/stryker-js), [mutmut](https://github.com/boxed/mutmut) |
| Coverage of a change, with lint results in the same report | [diff-cover](https://github.com/Bachmann1234/diff_cover) |

### Databases and APIs (`apei-backend`)

| When | Take |
|---|---|
| PostgreSQL migrations written in SQL | [migrationpilot](https://github.com/mickelsamuel/migrationpilot) or [squawk](https://github.com/sbdchd/squawk). The first uses PostgreSQL's own parser and 112 rules, the second also formats SQL and works in the editor. Ours reads Django, Rails, Alembic, TypeORM, and MySQL as well |
| Access rules should be tested against the running database | [database-sentinel](https://github.com/Farenhytee/database-sentinel) (Supabase, MongoDB). Ours reads files only |

### Web (`apei-web`)

| When | Take |
|---|---|
| The page can be opened in a browser | [axe-core](https://github.com/dequelabs/axe-core). It sees the finished page, ours only the source |
| Accessibility should be enforced on each edit | [accessibility-agents](https://github.com/Community-Access/accessibility-agents) |
| Design is the main job | [impeccable](https://github.com/pbakaus/impeccable) or [taste-skill](https://github.com/Leonxlnx/taste-skill). Our `frontend-design` is one short guide, and its effect is not measured |

### Infrastructure (`apei-infra`)

| When | Take |
|---|---|
| GitHub Actions in depth | [zizmor](https://github.com/zizmorcore/zizmor) |
| Policies for Terraform, CloudFormation, Kubernetes, and images | [checkov](https://github.com/bridgecrewio/checkov) |
| Kubernetes and Helm | [kube-linter](https://github.com/stackrox/kube-linter) |

### Data and office files (`apei-data`, `apei-office`)

| When | Take |
|---|---|
| The same data is checked on every run of a pipeline | [Great Expectations](https://github.com/fivetran/great_expectations); for dbt also the [dbt agent skills](https://github.com/dbt-labs/dbt-agent-skills) |
| You inherit a financial model and want a deep audit | [spreadsheet-auditor](https://github.com/petehottelet/spreadsheet-auditor), whose authors measured how many planted errors it finds |
| You build models, memos, or reports in finance, or review contracts as a lawyer | Anthropic's [financial-services](https://github.com/anthropics/financial-services) and [claude-for-legal](https://github.com/anthropics/claude-for-legal) |

### Research (`apei-research`)

| When | Take |
|---|---|
| You want to check references in the browser, without an install | [VeriBib](https://github.com/TakMashhido/VeriBib) |
| You write a paper from question to revision | [academic-research-skills](https://github.com/Imbad0202/academic-research-skills) |

### Building with AI (`apei-ai`)

| When | Take |
|---|---|
| You move your own code to a new Claude model | `/claude-api migrate` in Claude Code changes the code. Our scan finds the places and works in CI |
| A written rule should become a block in several agents | [ratchet](https://github.com/itsthecsguy/ratchet) |
| The tool should run the eval cases, not only score results | [promptfoo](https://github.com/promptfoo/promptfoo) (applications; now part of OpenAI, MIT license), [waza](https://github.com/microsoft/waza) (skills and agents), [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) (a skill against no skill) |

### Apps and contracts (`apei-apps`)

| When | Take |
|---|---|
| Preparing or appealing a store review | [app-store-compliance](https://github.com/mjmirza/app-store-compliance) |
| Godot, with the engine running | [unslop-godot](https://github.com/DeadInternetStudios/unslop-godot) |
| Solidity before an audit | [slither](https://github.com/crytic/slither) |

### Security

| When | Take |
|---|---|
| Problems should be caught while Claude writes | Anthropic's [security-guidance](https://code.claude.com/docs/en/security-guidance) plugin |
| A whole repository should be scanned | Anthropic's [claude-security](https://code.claude.com/docs/en/claude-security) plugin |
| Audits by security people | [Trail of Bits skills](https://github.com/trailofbits/skills) |

## Fields we do not cover

| Field | Go to |
|---|---|
| Video and social posts | [popost](https://github.com/PopostAI/popost) |
| Marketing: copy, SEO, conversion | [marketingskills](https://github.com/coreyhaines31/marketingskills) |
| Sales, support, product, and finance work with your own apps | Anthropic's [knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins) |
| Looking for a job | [career-ops](https://github.com/career-ops-hq/career-ops) |
| Memory across sessions | Claude Code's own [auto memory](https://code.claude.com/docs/en/memory) first, then [claude-mem](https://github.com/thedotmack/claude-mem) |
| Compliance frameworks: ISO 27001, SOC 2, HIPAA, and others | [GRC skills](https://github.com/Sushegaad/Claude-Skills-Governance-Risk-and-Compliance) |
| Formal proof that code meets its rules | [PDD Kit](https://github.com/githubnext/pdd-kit) |
| US court citations | [citation-verifier](https://github.com/rlfordon/citation-verifier) looks cases up at CourtListener. Our `reference-check` does not know case law |
| German e-invoices | [e-rechnung-de](https://github.com/Vanish-pixel/e-rechnung-de) checks them with the official rules. We have a [table of dates for five countries and the EU](../plugins/apei-office/skills/reconcile-lists/references/e-invoicing.md) |
| Turkish and Vietnamese privacy law | [kvkk-skills](https://github.com/EsraCil/kvkk-skills), [Turkish-Legal-Skills](https://github.com/efeketket/Turkish-Legal-Skills), [vn-law-check](https://github.com/mhfed/vn-law-check) |
| 3D printing | [idea-to-print](https://github.com/Rjxshr1/idea-to-print) (Chinese, with an English page) |

## Packs that prescribe a way of working

Such packs are popular, and for bug fixes the evidence is mixed at best. What was measured, and when a pack is worth it, is in [Do process packs help?](../prompts/english/workflows/ecosystem-discovery-guide.md#do-process-packs-help)

Something is missing or wrong here? Open an issue. A better tool than ours is a good reason to change this page.
