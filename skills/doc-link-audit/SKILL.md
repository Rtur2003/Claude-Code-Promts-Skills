---
name: doc-link-audit
description: Checks every link, image, and heading anchor in Markdown files and names the ones that lead nowhere, with line and suggestion. Use before publishing docs, merging a docs PR, or after renaming or moving pages, or when asked whether there are broken links, dead anchors, or orphan pages.
argument-hint: "[folder or file]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_links.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_links.py" *)
---

# Doc link audit

A renamed heading breaks every link to it, and no build fails. This script reads all Markdown files the way GitHub does and checks where each link goes.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_links.py"                     # everything under the current folder
python3 "${CLAUDE_SKILL_DIR}/scripts/check_links.py" docs --exclude 'archive/'
python3 "${CLAUDE_SKILL_DIR}/scripts/check_links.py" --orphans           # also list pages that nothing links to
python3 "${CLAUDE_SKILL_DIR}/scripts/request_links.py" docs --list       # the outside hosts that the pages link to
python3 "${CLAUDE_SKILL_DIR}/scripts/request_links.py" docs              # ask each of these links; needs network
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

Exit code 0 = no HIGH finding, 1 = a broken link (with `--strict`, MEDIUM counts too), 2 = no Markdown file was found or one could not be read. `--format json|sarif|github` is for CI. A comment `<!-- apei-allow: reason -->` on the line or the one above accepts a finding.

The second script is separate because it sends requests, so it is not approved in advance: Claude Code asks first. An address in a file can carry text out of your machine. It never asks addresses of this machine or a private network, also not after a redirect, and none that hold a password. `--skip-host HOST` leaves one out.

## What it reports

| Finding | Severity | Means |
|---|---|---|
| `broken-link` | HIGH | The file or image does not exist. The message names a file with the same or a similar name when there is one |
| `broken-anchor` | HIGH | The page exists, but no heading or `id` gives this `#fragment` |
| `wrong-case` | HIGH | `Docs/a.md` for `docs/a.md`: works on macOS and Windows, fails on GitHub and Linux |
| `space-in-target` | HIGH | `[x](my page.md)` is not a link in Markdown. Write `%20` or `<my page.md>` |
| `dead-url` | HIGH | Only from `request_links.py`: the site answers 404 or 410. Any other failure is listed as not checked |
| `site-link`, `root-relative-link`, `anchor-elsewhere` | MEDIUM | Works at most on a website built from these files, not on GitHub. Ask where the page is read |
| `undefined-reference` | MEDIUM | `[text][label]` without a line that defines the label |
| `orphan-page` | MEDIUM | Only with `--orphans`: no other page links to it or names it. READMEs, skills, agents, and templates are left out |
| `anchor-case`, `empty-link` | LOW | The anchor differs only in upper and lower case, or the target is empty |

## Fix them

1. Fix the target, not the symptom. If a page moved, one `git log --follow` shows where; replace all links to it at once.
2. For an anchor, decide which side is right. If other sites link to the old heading, put `<a id="old-name"></a>` above the new one.
3. Do not delete a link only because its target is missing. The text around it usually promises something that the reader now cannot find.
4. Run it again. New links can be wrong too.

## Traps

- GitHub turns each space into one hyphen and drops punctuation, so `Set up – now` becomes `set-up--now` with two hyphens. A leading emoji leaves a leading hyphen: `#-features`.
- A code fence inside a fence with the same number of backticks ends the outer one. From there on, code and text are swapped, and headings disappear. Use four backticks outside.
- Documentation generators have their own rules. When the script finds one (MkDocs, Docusaurus, VitePress, Hugo, Jekyll, mdBook, Starlight, Sphinx, and others), it also accepts links without `.md`, content folders, and other anchor spellings, and counts the routes it cannot judge. The strict build of the generator knows more, for example `mkdocs build --strict`: use that where it exists.

## Limits

- It does not read what a build adds: included fragments, generated API pages, ids from components. If the project joins pages with its own script, expect false alarms there and use `--exclude`.
- Links in a format other than Markdown are not read. HTML inside Markdown is, for `href`, `src`, `id`, and `name`.
- A file that exists only on your machine, because git ignores it, counts as existing.
- A resolved link can still point to the wrong or an outdated page.

Measured on 23 December 2026: 72 open-source projects with 10,181 pages gave 114 HIGH findings. Of 80 read by hand, 2 were false (ids that a component creates, and a page written for rustdoc). In 10 more projects with 2,930 pages it gave 314; 98 of those sit in page fragments that pre-commit.com and Mermaid join with their own scripts.

## Remember

> Zero broken links means that every link arrives somewhere. Whether it is the right place, a reader has to say.
