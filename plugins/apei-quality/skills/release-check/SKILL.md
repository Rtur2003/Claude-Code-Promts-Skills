---
name: release-check
description: Shows what a package would really publish and flags .env files, keys, agent settings, missing entry files, and versions that disagree. Use before npm publish, a PyPI upload, cargo publish, or a release tag, or when someone asks "what is in this tarball" or "is this ready to publish".
argument-hint: "[dist/* | pkg.tgz | .]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_release.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_release.py" *)
---

# Release check

A published version cannot be taken back: mirrors keep it, and registries refuse the same number twice. Tests run against your folder, not against the package, so nobody notices a missing file or an extra one. This script looks at the package itself.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_release.py"                                 # this project: versions, tags, changelog, npm contents; also actions and Claude Code plugins
python3 "${CLAUDE_SKILL_DIR}/scripts/check_release.py" dist/*.whl dist/*.tar.gz        # built packages
npm pack --dry-run --json --ignore-scripts | python3 "${CLAUDE_SKILL_DIR}/scripts/check_release.py" -
python3 "${CLAUDE_SKILL_DIR}/scripts/check_release.py" --as-package public             # a folder that is uploaded as it is
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

It reads npm tarballs, wheels, sdists, crates, gems, VSIX, NuGet, and zip files in memory. It extracts and runs nothing, and never prints a secret. Build first: an unbuilt project has no `dist/` to look at. A GitHub Action or a Claude Code plugin has no archive, so there the script reads every file that is in git.

Exit code 0 = nothing blocking, 1 = at least one HIGH finding, 2 = something could not be checked. In a project folder, 2 is normal when only the build tool can say what goes in; the output names the command to run.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `secret`, `env-file`, `git-folder` | HIGH | A key, a `.env` with values, or the `.git` folder would be public |
| `agent-settings` | HIGH | `.claude/settings.local.json`: approved commands in it often hold passwords |
| `missing-entry` | HIGH | `main`, `exports`, a command, or a wheel's entry point names a file that is not in the package. Also a file that `action.yml` needs and git does not have. MEDIUM or LOW when only some users are affected |
| `missing-tag` | HIGH | The README says `owner/repo@v4`, and there is no such tag or branch |
| `missing-install-script` | HIGH | `postinstall` runs a file that was not packed, so installing fails |
| `local-dependency` | HIGH | `workspace:`, `file:`, or `link:` in the published dependencies |
| `tag-mismatch`, `version-mismatch`, `empty-package` | HIGH | The tag, a lock file, or `__version__` says another version; a wheel has no code. MEDIUM for manifests of different ecosystems |
| `tag-to-create` | MEDIUM | The README already names the tag of this version. Create it with the release |
| `source-maps` | MEDIUM | Maps with your full source, in a package without an open licence |
| `agent-files`, `data-file`, `node-modules`, `generic-top-level`, `no-shebang`, `changelog-gap`, `already-tagged`, `missing-files-entry` | MEDIUM | Read the message; each needs a decision |
| `tests-included`, `leftovers`, `large-file`, `sample-secret`, `dead-source-maps`, `local-path`, `no-licence`, `no-readme` | LOW | Size and tidiness |

## Act on the findings

1. **A real secret that was published once is burned.** Revoke it first, then fix the package. Removing or deprecating the version does not help.
2. Fix leaks with an allow-list, not with one more ignore line: `files` in `package.json`, `include` in `Cargo.toml` or `pyproject.toml`. New private files then stay out by default.
3. For a missing file, correct the build or `files`, build again, and check the new archive.
4. Install the archive in an empty folder and import it once before you publish: `npm install ./pay-1.2.0.tgz`, or `pip install dist/*.whl` in a new environment.
5. Do not publish, tag, or unpublish unless the user asked for exactly that.

## Traps

- **npm does not leave out `.claude/`.** Its list of files that are always ignored has `.git`, `.npmrc`, and `node_modules`, but no agent folders ([docs](https://github.com/npm/cli/blob/latest/docs/lib/content/configuring-npm/package-json.md)). A project without `files` ships them.
- **An `.npmignore` switches `.gitignore` off** for the package. Adding one with a single line can publish everything that git ignored.
- **`npm publish` does not replace `workspace:` versions.** pnpm does when it packs ([docs](https://github.com/pnpm/pnpm.io/blob/main/docs/workspaces.md)). Publish with the tool that manages the workspace.
- **`npm pack --dry-run` runs your `prepack` and `prepare` scripts.** `--ignore-scripts` stops that, but then nothing is built either.
- **npm packs a `node_modules` folder that lies inside a listed folder**, although its documentation says it cannot be included. We saw this with npm 10.9.9 on 23 December 2026.
- **`claude plugin tag` creates `<plugin name>--v<version>`.** A README line such as `uses: owner/repo@v4.0.0` needs a tag `v4.0.0` as well.
- **GitHub builds nothing for an action.** What `main:` names must be in the tagged commit, and most projects ignore `dist/`.
- **A `tests/` folder at the top of a wheel** is installed as the package `tests` for every project in that environment.
- An old `dist/` keeps files from earlier builds. Build into an empty folder.

## When a dedicated tool is better

[publint](https://github.com/publint/publint) and Are The Types Wrong check `exports` against real resolution rules. `twine check` validates PyPI metadata, and `cargo publish --dry-run` compiles the crate. For keys in the whole history, use gitleaks or TruffleHog.

## When not to use it

Not for container images, app store builds, or deployments. To write the changelog, use `changelog-from-commits` in the `apei` plugin.

## Measured

On 23 December 2026 we read public archives from npm, PyPI, and crates.io as data. After tuning on 68, the first run on 78 others gave 1 HIGH, 1 MEDIUM, and 30 LOW findings. The HIGH and the MEDIUM were false: a test key in `t/unit/`, and a `node_modules` folder that was test data. We fixed both. The final script reports no HIGH on all 146 archives, and two MEDIUM: entries in `rxjs` and `three` that name files the packages do not have. Popular packages are clean, so this shows few false alarms, not how many leaks it finds.

On 24 December 2026 we added the checks for actions, plugins, and named tags. Fourteen action repositories gave no finding about tags or missing files. Among the plugin repositories we had at hand, one HIGH was left, and it was right: a published `.claude/settings.local.json`. We corrected the rules on the same repositories, so expect some false alarms on others.

## Limits

- It predicts npm contents only when `files` lists plain files and folders and no script builds them. In all other cases it asks for npm's own list.
- It knows common key formats. A password without a known shape is not found, and files over 3 MB are listed but not searched.
- Named tags are looked up in your clone. Run `git fetch --tags` first; a shallow clone without tags is reported as not checked.
- Whether the version number is right for the change is not judged.

## Remember

> Check the archive, not the folder. What is in it is public for good, and what is missing breaks the first install.
