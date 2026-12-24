---
name: dependency-check
description: Asks the public registries whether packages really exist, and flags invented names, removed versions, typos of popular names, new and deprecated packages. Use before installing a package an AI suggested, after a change adds dependencies, or when an install fails with a 404. Covers npm, PyPI, crates.io, Go, and more.
argument-hint: "[npm:<name> | pypi:<name> | go:<module> | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" *)
---

# Dependency check

Models sometimes invent package names that sound right, and attackers register such names. A name that merely looks plausible is not evidence. This script asks the registry.

## Run it before the install, not after

Installing runs code. Check first:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" npm:zod pypi:httpx==0.28.1 crates:serde
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" --base main     # what this branch added since it left main
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py"                 # every manifest in the project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_deps.py" --list          # what would be looked up; no network
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

Prefixes: `npm`, `pypi`, `crates`, `go`, `gem`, `composer`, `nuget`, `pub`, `hex`, `maven` (`maven:<group>:<artifact>`). The files it reads for each are listed in [references/registries.md](references/registries.md).

Exit code 0 = no problem found, 1 = HIGH finding, 2 = something could not be checked. Exit 2 is not a pass.

Other options: `--exclude REGEX` skips manifests such as test fixtures, `--strict` fails on MEDIUM too, `--format json|sarif|github` is for CI, and a comment `apei-allow: reason` on the line accepts a finding.

## What each finding means

| Finding | Severity | What to do |
|---|---|---|
| `not-found` | HIGH | The name does not exist. Do not install, and do not guess a similar name: find the package in the library's own documentation |
| `removed-version` | HIGH | This version was published and then taken down. Search lockfiles, caches, and CI for it, and find out why it was removed before you only change the number |
| `version-not-found` | HIGH | That exact version is not on the registry. Pick one that is |
| `removed-malware`, `quarantined`, `unpublished` | HIGH | The registry took it down. Remove it, and check whether it was ever installed |
| `lookalike` | HIGH if young with few releases, else MEDIUM | One typo away from a popular package. Confirm which one was meant. Packages at least three years old with eight or more releases, such as `preact`, are not reported |
| `import-name` | MEDIUM | `sklearn` or `dotenv` is what you import or say; the package has another name, which the message gives |
| `new-package` | MEDIUM | First published within 30 days (`--new-days`). Open its repository before trusting it |
| `placeholder` | HIGH, or MEDIUM when the owner names a project page | Its own summary says "placeholder", "reserved", or "slopsquatting research". There is nothing to use; people register names that models invent. Find the real package. Also MEDIUM for empty packages that npm holds back, such as `fs` |
| `thin-package` | MEDIUM | One release, no project page, and less than a year old or without any description. Read its files before you install it |
| `deprecated` | MEDIUM | Deprecated, yanked, retired, or abandoned. Read the message; it usually names the replacement |
| `install-script` | MEDIUM | npm package that runs code at install time. Common for native tools such as `esbuild`; suspicious elsewhere |
| `known-malware`, `past-malware`, `known-vulnerability` | by record | Only with `--osv` |
| `license-missing`, `license-unclear`, `license-limited`, `license-copyleft` | LOW | Only with `--licenses` |

For Maven, a missing name or version is MEDIUM, because a `settings.xml` on another machine can add repositories.

## Known malware and vulnerabilities

`--osv` asks [OSV](https://osv.dev) about every name. With an exact version it reports known vulnerabilities and the nearest version that fixes them. Without one, or with a range such as `^1.2.3`, it reports only malware: HIGH when the whole package or its newest version is listed, LOW (`past-malware`) when an older version was compromised, as with `chalk` 5.6.1. What gets installed is in the lockfile. For the whole tree use a tool that reads it, such as `osv-scanner`, `npm audit`, `pip-audit`, or `cargo audit`.

## Licenses

`--licenses` lists what the registries say, for npm, PyPI, RubyGems, Packagist, NuGet, pub.dev, and Hex, and points at packages with no license, an unclear one, one that is not open source, or strong copyleft (GPL, AGPL, SSPL). For crates.io, Go, and Maven it says "not known". It reads names that authors typed, not license files, and gives no legal advice.

## Privacy

Package names go to the public registries, one request or a few for each name. `--osv` also sends names, and exact versions where there are any, to `api.osv.dev`; it is off by default.

Never sent: packages that a manifest in the same repository defines, names that the project assigns to a private registry (npm scopes, uv and Poetry sources, `GOPRIVATE`, NuGet mappings, and others), and names that match `--private '@acme/*'`. When a private registry replaces the default for a whole project, no name of that ecosystem is sent, the output says why, and the exit code is 2. `--public 'name*'` sends the ones you know to be public. A name you type follows the same settings. Use `--list` first if you are unsure.

## Limits

- Existing is not the same as safe. Read the repository of a package that nobody around you has used.
- It checks declared dependencies, not the transitive tree. It reads no lockfile. `// indirect` lines in `go.mod` are skipped.
- `environment.yml`, `Package.swift`, `build.sbt`, `Podfile`, and a few more are not read. They are named under `NOT CHECKED`; with `--base`, one that changed gives exit code 2.
- A range, which includes a bare `1.2.3` in `Cargo.toml`, is not checked against the published versions. Only exact pins are.
- Only npm records that a removed version once existed. Elsewhere the message says that the registry cannot tell.
- The lookalike list covers a few popular packages for each registry, and well-known npm scopes (`@hestjs/core`).
- An invented name that somebody filled with a real, finished package looks like any other package.
- crates.io, Go, and Maven do not tell in the answers used here whether a package has a project page, so `thin-package` and `placeholder` do not apply to them.

Measured on 24 December 2026:

- **27 names that models invented and somebody registered later** ([slopgauge](https://github.com/moelsaka01/slopgauge)): 20 HIGH, 1 MEDIUM. The other 6 are now real packages by other people. The rules were written with this list in view.
- **1,571 good names of the same list:** the two new rules gave no HIGH and 8 MEDIUM. Six of the 8 say themselves that they hold no code yet.
- **27 open-source projects, 1,966 packages:** 5 HIGH, all made-up names in test files. **1,783 packages from 12 lockfiles:** 1 lookalike, a false alarm that is fixed, and 6 HIGH from a mistake with Rust versions such as `1.2.3+spec-1.1.0`, also fixed.
- `--osv` was built from OSV's API documentation and tested with stubbed answers in the shape of published records. It was not run against the live service.

## Remember

> Check the name before the install. A registry answer is evidence; a familiar-sounding name is not.
