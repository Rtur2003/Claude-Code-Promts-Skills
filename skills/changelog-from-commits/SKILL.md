---
name: changelog-from-commits
description: Prints a grouped changelog from Conventional Commits, with breaking changes and their explanation first. Use when cutting a release, writing a CHANGELOG entry or release notes, or summarizing what changed since a tag.
argument-hint: "[from-ref] [to-ref]"
allowed-tools: Bash(bash "${CLAUDE_SKILL_DIR}/scripts/generate.sh" *)
---

# Changelog from commits

A changelog written from memory of the diff can miss entries. This script reads `git log` and sorts each commit by the type its author declared ([Conventional Commits](https://www.conventionalcommits.org/)). Nothing is left out: what has no known type is listed under Other.

## Run it

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/generate.sh"                              # since the last release tag, to HEAD
bash "${CLAUDE_SKILL_DIR}/scripts/generate.sh" v1.2.0                       # since that tag, to HEAD
bash "${CLAUDE_SKILL_DIR}/scripts/generate.sh" v1.2.0 v1.3.0 > entries.md   # between two refs
```

It needs `git`, `awk`, and `bash` 3.2 or newer. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

The Markdown goes to stdout. The range goes to stderr when the script chose the start itself. **Read that line.** In a monorepo with one tag per package, the last tag may belong to another package.

| Exit code | Meaning |
|---|---|
| 0 | Printed, or no commit in the range (it says so on stderr) |
| 2 | Not a repository, an unknown ref, or a shallow clone whose history ends inside the range |

In CI, `actions/checkout` fetches one commit and no tags by default. Set `fetch-depth: 0`.

## How it decides

- **Start:** the nearest tag that names a finished release, such as `v1.2.3`, `1.2`, or `pkg-1.2.3`. Tags such as `v2-rc`, `v2.0.0-beta.1`, and `nightly` are skipped and named on stderr. Pass a start yourself to use one.
- **Breaking changes:** a `!` before the colon, or a `BREAKING CHANGE:` footer. The text of the footer is printed below the entry, because that sentence is what the reader has to act on.
- **Reverts:** `revert:` commits and the `Revert "..."` subject that `git revert` writes, with the hash of the reverted commit.
- **Other:** every subject without a known type (`feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci`, `style`, `revert`, `chore`). A long Other section describes the commit history; it is not a parsing error.
- **Merge commits** are left out. The commits they bring in are listed.

## After generating

1. Read Other and move what belongs elsewhere.
2. When both a commit and its revert are in the range, delete both entries. The release contains neither.
3. A `!` without a footer has no explanation. Look at the commit and write what the user has to change.
4. Drop `chore`, `ci`, `test`, and `style` entries if the changelog is for users of the product.
5. Add the version header and the date. The script does not invent them.

## Limits

- It trusts the declared type. A breaking change that nobody marked appears as an ordinary entry.
- It does not rewrite subjects, merge similar entries, or link to issues.
- Not measured on public projects; the tests use made-up histories. Skip it for a handful of commits, which you can read yourself, and where release notes already come from a tool such as release-please or changesets.
- Not for repositories without a commit convention: everything lands in Other, and reading the pull requests is the better source.

## Remember

> The grouping is a fact from the commit messages. The wording for your readers is still yours to write.
