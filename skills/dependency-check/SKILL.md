---
name: dependency-check
description: Use before installing a package an AI suggested, after a change adds dependencies, or when an install fails with a 404 — when you need to know whether a npm, PyPI, or crates.io package really exists, is the one intended, and is not brand new, deprecated, or a typo of a popular name.
argument-hint: "[npm:<name> | pypi:<name> | crates:<name> | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" *)
---

# Dependency Check

Models sometimes invent package names that sound right, and attackers register such names. A name that merely looks plausible is not evidence. This script asks the registry.

## Run it before the install, not after

Installing runs code. Check first:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" npm:zod pypi:httpx==0.28.1 crates:serde
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" --base main     # what this branch added
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py"                 # every manifest in the project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" --list          # what would be looked up; no network
```

On Windows, run `python` instead of `python3`. It reads `package.json`, `requirements*.txt`, `pyproject.toml` (PEP 621, dependency groups, Poetry), and `Cargo.toml`. TOML needs Python 3.11 or newer. Exit code 0 = no problem found, 1 = HIGH finding, 2 = something could not be checked, or no readable manifest was found. Exit 2 is not a pass.

## What each finding means

| Finding | Severity | What to do |
|---|---|---|
| `not-found` | HIGH | The name does not exist. Do not install, and do not guess a similar name: find the package in the library's own documentation |
| `version-not-found` | HIGH | That exact version was never published. Pick one from the registry |
| `removed-malware`, `unpublished` | HIGH | The registry took it down. Remove it, and check whether it was ever installed |
| `lookalike` | HIGH if under a year old, else MEDIUM | One typo away from a popular package. Confirm which one was meant. Packages at least three years old with eight or more releases, such as `preact`, are not reported |
| `new-package` | MEDIUM | First published within 30 days (`--new-days`). Open its repository before trusting it |
| `deprecated` | MEDIUM | Read the message; it usually names the replacement |
| `install-script` | MEDIUM | npm package that runs code at install time. Common for native tools such as `esbuild`; suspicious elsewhere |

## Privacy

Package names go to the public registries. When the names come from your manifests, two groups are never sent: packages that another manifest in the same repository defines (workspace siblings), and scopes that `.npmrc` maps to a private registry. A name you type on the command line is sent as typed, unless its scope is private. For other internal names add `--private '@acme/*'` or `--private 'acme-*'`, and use `--list` first if you are unsure.

## Limits

- Existing is not the same as safe. This does not look for known vulnerabilities; run `npm audit`, `pip-audit`, or `cargo audit` for that.
- It checks declared dependencies, not the full transitive tree.
- Files such as `go.mod`, `Pipfile`, `setup.py`, or `Gemfile` are not read. The summary names them under `NOT READ`; with `--base` that does not change the exit code.
- A range such as `^1.2.3`, which includes a bare `1.2.3` in `Cargo.toml`, is not checked against the published versions. Only exact pins are.
- The lookalike list covers popular packages only.

## Remember

> Check the name before the install. A registry answer is evidence; a familiar-sounding name is not.
