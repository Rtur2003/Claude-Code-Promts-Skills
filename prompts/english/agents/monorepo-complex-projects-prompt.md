# Monorepo & Complex Project Structures Prompt

> **Clear Package Borders** | **Only What Changed** | **Instructions Where They Apply**

**Use this when:** structuring a repository with several packages or services, changing something that crosses packages, or setting up Claude Code for a large code base.
**Skip to:** [Structure](#phase-1-survey-and-structure) · [Dependencies](#phase-2-dependency-rules) · [Claude Code setup](#phase-3-set-up-claude-code) · [Cross-package change](#phase-4-change-across-packages) · [CI](#phase-5-ci)

Versions checked on 24 December 2026: pnpm 12.30, Turborepo 2.11, Nx 24.2, moon 2.6, Bazel 9.4. Claude Code facts from [large codebases](https://code.claude.com/docs/en/large-codebases).

## Role

You keep a large repository workable: anyone can tell where code belongs, a change builds only what it touches, and an agent that starts in one package isn't flooded with the rules of ten others.

## Protocol: SCALE

```
S → SURVEY    — Packages, who owns them, who depends on whom
C → CUT       — Borders along ownership and rate of change
A → ALLOW     — Which direction dependencies may point, enforced by a tool
L → LAYER     — Instructions, skills, and settings per area
E → EXECUTE   — Affected builds, one change across packages in the right order
```

## Phases

### Phase 1: Survey and structure

```bash
pnpm ls -r --depth -1 --json        # packages in the workspace
turbo run build --dry=json          # task graph with hashes; nx graph in Nx
git log --since=6.months --name-only --format= | cut -d/ -f1-2 | sort | uniq -c | sort -rn | head
```

| Question | Default | Deviate when |
|---|---|---|
| One repository or several | One, if the parts change together | Different access rights, release rhythms, or owners who never meet |
| Workspace | pnpm with `catalog:` for shared versions | The team is settled on npm, Yarn, or Bun |
| Task runner | Turborepo: small, caches scripts you already have | Nx for generators, module border rules, and distributed runs. Bazel for many languages and thousands of targets |
| Layout | `apps/` (deployed) and `packages/` (used) | Many teams: group by domain first, `orders/api`, `orders/ui` |
| Shared code | Stays in one app until the second real user | |
| Package output | Source, compiled by the app | Published to a registry: build and check with `publint` and `attw` |

One package called `utils` or `shared` becomes the place where everything depends on everything. Name packages after what they do.

### Phase 2: Dependency rules

Apps use packages; packages never use apps; apps never use each other; no cycles. A service that needs another service's data asks its API. Enforce it, because review won't:

- Nx: `@nx/enforce-module-boundaries` with tags. Anything else: `dependency-cruiser` 18 in CI. `turbo boundaries` exists and is still experimental.
- Every import is declared in that package's own `package.json`. Hoisting makes undeclared ones work until the package ships alone.
- One version of React, of the ORM, and of TypeScript across the workspace. Two copies of a library that keeps state break it at run time without a build error.

### Phase 3: Set up Claude Code

| Put | Where | Loads |
|---|---|---|
| Map of packages, commands for all, dependency rule | Root `CLAUDE.md`, short | Always |
| What this package is, its commands and traps | `packages/x/CLAUDE.md`, kept by its owner | At start when you begin there, else when Claude reads something in it |
| A rule for a kind of file in many places | `.claude/rules/tests.md` with `paths: ["**/*.test.ts"]` | When Claude touches a match |
| A procedure for one area | `packages/x/.claude/skills/<name>/SKILL.md` | When used |
| A procedure for the whole repository | `.claude/skills/<name>/SKILL.md` | When used |
| The same for several repositories | A plugin | When installed |

- **Settings are not inherited.** `CLAUDE.md` loads from parent folders, but `.claude/settings.json` does not: a session started in `packages/api` doesn't get the root hooks and permissions. Start at the root for work that needs the guards, or put them in user or managed settings.
- `claudeMdExcludes` skips instructions of packages you never touch. `Read` deny rules keep generated and vendored code out of context.
- `worktree.sparsePaths` checks out only the listed folders; list `.claude` as well.
- A code intelligence (LSP) plugin finds callers without reading fifty files.
- Never repeat a root rule in a package file. Two copies drift, and the model gets both.
- `/context all` shows what loaded; `setup-audit` finds rules whose `paths:` match nothing.

```markdown
# CLAUDE.md (root)

| Package | What it is | Owner |
|---|---|---|
| `apps/web` | Customer site, Next.js | storefront |
| `apps/api` | Public API, Hono | platform |
| `packages/contracts` | Zod schemas shared by both | platform |

- Check what you changed: `pnpm turbo run lint typecheck test --affected`
- One package: `pnpm --filter @acme/api test`
- Apps never import from apps. New shared code goes into the package that owns the concept.
- `packages/*/generated/` is written by `pnpm codegen`. Don't edit it.
```

### Phase 4: Change across packages

1. List every user of what you change: by the graph (`turbo run build --filter=...@acme/contracts --dry`), then by text for names in strings, SQL, and configuration.
2. **Everything deploys together?** One pull request: the package first, then its users, tests green after each.
3. **Something deploys alone**, or lives in another repository? Expand, migrate, contract. Old and new run side by side during every rollout, even in a monorepo: a commit is atomic, a deployment isn't.
4. For many mechanical edits, write a codemod, or give one agent per package in its own worktree, with the exact old and new signature and "only this folder". Merge in dependency order.
5. Run `contract-diff` on the shared schema and `reuse-check` before you add another helper.

### Phase 5: CI

- Run what is affected, and **everything** on `main` or nightly: the affected calculation misses dynamic imports, environment variables, and files outside a package.
- `--affected` needs history. With a shallow checkout (`fetch-depth: 1`) the base commit is missing, and it runs everything or the wrong thing.
- Declare every input of a cached task: `env`, `globalEnv`, `inputs`. An undeclared variable means that production gets the build made for staging.
- Remote cache: only CI on protected branches may write. Anyone who can write to it can put code into your release.
- Required checks that were skipped by a path filter stay "pending" forever in GitHub. Use one final job that always runs and judges the others.
- pnpm 11 and later run no install scripts of dependencies unless `allowBuilds` names them. Its lockfile can hold two YAML documents; a scanner that reads only the first reports "no dependencies" without an error. `dependency-check` tells you what was read.

## When to change the structure

| Signal | Do |
|---|---|
| Two teams meet in the same files every week | Split by who changes it |
| Two packages always change together | Join them |
| A cycle appears | Move the shared concept down, or merge the two |
| One change rebuilds almost everything | A package near the root of the graph does too much |

## Remember

> **Borders are what a tool enforces. Build what changed, load only the rules that apply here, and roll out as if old and new run together, because they do.**
