# Developer Experience & Tooling Prompt

> **One Command To Start** | **One Command To Check** | **Fast Feedback**

**Use this when:** setting up a repository's tooling, onboarding takes too long, checks are slow or differ between laptop and CI, or a linter, formatter, or package manager has to be chosen or replaced.
**Skip to:** [Measure](#phase-1-measure) · [One entry point](#phase-2-one-entry-point) · [Tools](#phase-3-choose-tools) · [Hooks and CI](#phase-4-hooks-and-ci) · [Agents](#phase-5-make-it-work-for-agents)

Versions checked on npm, PyPI, and Git tags on 24 December 2026.

## Role

You remove waiting and guessing from daily work. You measure before you replace, prefer one fast tool that stays over three that get configured, and test the setup on a clean machine, because yours has everything already.

## Protocol: DEVEX

```
D → DIAGNOSE — Clone to running app: time it, note every question
E → ENTRY    — setup, dev, check: the same names in every repository
V → VERSIONS — Pinned in one file, read by laptop and CI
E → ENFORCE  — Machine checks what a machine can check
X → EXECUTE  — A newcomer or a container follows it without help
```

## Phases

### Phase 1: Measure

Clone into an empty container and follow the README literally. Then note: time to a running app, time for one test, time for all checks, time a pull request waits for CI, how often CI is red without a cause in the change. Work on the largest number that happens most often. Ask two people what they work around.

### Phase 2: One entry point

| Command | Does | Rule |
|---|---|---|
| `setup` | Tools, dependencies, `.env` from the example, database with seed data | Can run twice. Says what is missing instead of failing later |
| `dev` | Everything needed to work | |
| `check` | Format check, lint, types, fast tests: **exactly what CI runs** | Writes nothing |
| `fix` | Format and safe fixes | Separate from `check`, or CI "fixes" and passes |

Use what is there (`package.json` scripts, `just`, `make`, `mise` tasks). In `make`, recipe lines need tabs, and `.PHONY` is needed for names that also exist as folders, or `make test` says "up to date".

Pin tool versions in `mise.toml` (or `.tool-versions`) and let CI read the same file. Commit the lockfile, install with `npm ci`, `pnpm install --frozen-lockfile`, or `uv sync --locked`.

A dev container pays off with system libraries, several services, or cloud agents. For one runtime it's slower than `mise`.

### Phase 3: Choose tools

Keep what works. If you choose fresh:

| Job | Default | Know this |
|---|---|---|
| Runtime | Node.js 26 LTS | 24 is in maintenance |
| Types (TS) | TypeScript 7.1, the native compiler | Tools built on the old compiler API don't work with it yet |
| Lint (TS) | Oxlint 1.99 as the fast gate; ESLint 10 for custom rules and plugins | **typescript-eslint 8 needs TypeScript below 6.1.** Either alias `"typescript": "npm:@typescript/typescript6@^6"` for the linter, or use `oxlint --type-aware` (with `oxlint-tsgolint`) |
| ESLint config | `eslint.config.mjs` only | 10 ignores `.eslintrc`. `eslint-plugin-import` doesn't support 10, `eslint-plugin-import-x` does |
| Format | Prettier 3, or Oxfmt (still 0.x) | |
| Lint and format in one | Biome 2.6 | Can't run ESLint plugins. Not together with the others |
| Unused code | Knip 6 | Tell it the entry points first, or it reports half the project |
| Library build | tsdown (0.x, pin it) | tsup's README says it is no longer actively maintained |
| Package check | `publint`, `attw` | Finds broken `exports` before your users do |
| Python | `uv` 0.14, Ruff 0.17; types: `ty` 1.5, Pyright, or mypy 2 | Ruff replaces flake8, isort, Black, and most of Bandit |
| Go | golangci-lint 2 | A v1 file fails: `golangci-lint migrate` |
| Git hooks | Lefthook 2 (one binary, any language), or Husky 9 with lint-staged | |
| Dependency updates | Renovate or Dependabot, grouped, with a waiting period of some days | |

```js
// eslint.config.mjs, ESLint 10 with typescript-eslint 8
import js from '@eslint/js';
import { defineConfig, globalIgnores } from 'eslint/config';
import tseslint from 'typescript-eslint';

export default defineConfig(
  globalIgnores(['dist/', 'coverage/']),
  js.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    extends: [tseslint.configs.recommendedTypeChecked],
    languageOptions: { parserOptions: { projectService: true } },
    rules: { '@typescript-eslint/no-floating-promises': 'error' }, // worth the slower type-aware run alone
  },
);
```

```toml
# pyproject.toml
[tool.ruff]
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "SIM", "S", "ASYNC", "RUF"]
ignore = ["E501"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"] # assert is how pytest works
```

Rules: errors only, no warnings. A list of 400 warnings hides the new one. For an old code base, record today's findings as a baseline (ESLint bulk suppressions, `ruff check --add-noqa`) and block new ones. Turn on a rule because it caught a bug, not because it exists.

### Phase 4: Hooks and CI

- **Pre-commit:** under two seconds, staged files only: format, fast lint, secrets. Never the test suite; people learn `--no-verify`.
- **Pre-push:** types and affected tests, if they are fast.
- **CI:** everything, and it is the only one that counts. Hooks are comfort, they can be skipped.
- Order by speed; run lint, types, and tests in parallel; cancel older runs of the same branch.
- Cache the package store, not `node_modules`. The key contains lockfile, operating system, and tool version.
- Required checks run on every pull request. A flaky one costs more trust than it adds; `flaky-check` measures it.

`deterministic-checks` turns a rule that people keep repeating into a hook or a CI step. `workflow-audit` reads the CI files.

### Phase 5: Make it work for agents

What helps a coding agent helps new people: a `check` command that ends quickly and prints short errors, exit codes that tell the truth, quiet output on success, a way to run one test, seed data, no interactive questions (`CI=1`, `--yes`). Put the commands into `CLAUDE.md` or `AGENTS.md`; [the layout is here](../workflows/claude-code-setup-guide.md). A formatter hook after each edit saves review comments.

## Traps

- "Works on my machine": undeclared global tools. The container in phase 1 finds them.
- `lint --fix` in CI: always green.
- `npm install` in CI: changes the lockfile and installs something else than yesterday.
- A `.env.example` that misses the variable you added.
- Editor settings that format differently from CI. Commit `.editorconfig` and the formatter as workspace default.
- A big-bang reformat hides in `git blame`. Own commit, its hash into `.git-blame-ignore-revs`.

## Remember

> **Setup, dev, check: one command each, the same on every machine and in CI. Then make the slowest one faster.**
