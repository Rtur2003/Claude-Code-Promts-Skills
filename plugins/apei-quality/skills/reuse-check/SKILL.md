---
name: reuse-check
description: Lists the functions a project already has before you write one, finds copies and unused functions in a change, and compares two similar files or folders. Use before adding a helper, when someone asks "is there already a function for this", after an agent added code, or before merging two nearly identical services.
argument-hint: "--index src [--match date] | [--base main] | --compare <a> <b>"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" *)
---

# Reuse check

Agents write a new helper because they never saw the old one. In one study, a plain list of signatures raised the reuse of earlier functions from 30.0% to 67.8%, while showing the full source did not help ([arXiv 2609.35357](https://arxiv.org/pdf/2609.35357); that setting also told the model to reuse code, so the list alone may do less). So read the list before you write, check the change afterwards, and compare before you merge two modules.

## Before you write

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" --index src lib                    # one line per function and class
python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" --index src --match date time      # only matching names, signatures, and paths
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file.

Search for the thing, not for the name that you would have chosen: `--match retry backoff attempt`, not `--match withRetries`. Open the candidates and read them before you decide. Then say which one you use, or why none fits.

## After you wrote

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py"                   # uncommitted work
python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" --base main       # everything this branch added
```

Exit code 0 = checked, 1 = a MEDIUM finding with `--strict`, 2 = nothing could be checked. The script only reads files.

| Rule | Severity | Meaning |
|---|---|---|
| `copied-block` | MEDIUM or LOW | Added lines repeat code that exists elsewhere, also when names were changed. MEDIUM from 120 tokens on, if the names are the same too and the block has logic in it |
| `unused-function` | MEDIUM or LOW | Nothing mentions the new function. LOW when it is public, because users of the package may call it. Functions that a framework may call are not listed; the last lines say how many and which |
| `same-name-exists` | LOW | A function with this name and number of parameters exists in another file. Only names of two or more words count, such as `parse_date` |

## Act on the findings

1. Open both places. The question is not whether the text is equal, but whether the two have to change together.
2. If they do, call the existing code. If it does almost the right thing, extend it and run its tests. Move it only if neither file can sensibly import the other.
3. If they only look alike, keep both and say why in a comment: `apei-allow: billing and shipping round differently on purpose`.
4. Delete unused functions. Do not keep them for later, and do not add a call to silence the finding.

Two similar places are often fine; a shared function with five flags is worse than either. Do not merge code from different teams or services to remove ten equal lines.

## Before you merge two similar modules

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/find_reuse.py" --compare services/order.py services/invoice.py    # or two folders
```

It pairs the functions, reads `order` and `invoice` as the same word (`--rename order=invoice` when it guesses wrong), ignores comments and layout, and prints what is equal, what differs and in which lines, and what only one side has. `--limit 0` shows every line.

1. **Every line under "different in places" is a question, not an error.** Was it meant? `git log -L <start>,<end>:<file>` shows the commit that made it. A bug fix that reached one side only is an accident; another tax rate is not. Give the user the list with your reading of each line, and ask about the ones that history does not explain.
2. Read "but it uses `X`, which differs". The function is equal in text and not in effect.
3. Before you move anything, run the tests of both sides. Where an equal function has no test, write one against each side first.
4. Move the equal functions first, one commit. Then those with one deliberate difference: pass the value in (`tax_rate`), not a flag that says who calls (`is_invoice`).
5. Leave "same name, different code" and deliberate differences in their own modules. If little is equal, say that a merge is not worth it.

## Traps

- **A name can be used without being written.** Frameworks, decorators, reflection, and strings built at run time call functions that no text mentions. The script leaves out decorated functions, common entry points, and default exports, and names them at the end, but it cannot know your plugin system.
- **A mention is not a call.** A comment or a changelog that names the function counts as use here. For certainty use knip (JavaScript and TypeScript), vulture (Python), or `staticcheck` (Go).
- For copies in a whole code base, use [jscpd](https://github.com/kucherenko/jscpd). This script reports only what your change adds.

## When not to use it

Not for tests, where clear repetition is often better than sharing. Not on a branch that moves code around: read that diff yourself.

## Measured

On 24 December 2026 we replayed 187 commits of eight public projects (healthchecks, mealie, karakeep, miniflux, umami, jellyfin-web, hedgedoc, homepage), 1,551 changed files. The script reported no MEDIUM and 5 LOW findings, all in karakeep. One is a real copy. Four are definitions of database tables that resemble each other, which is noise.

We also planted 120 copies of existing functions in six projects (healthchecks, miniflux, memos, mealie, pocketbase, filebrowser):

| Planted | Found |
|---|---|
| Exact copy | 104 of 120 |
| Four names changed everywhere | 94 of 120 |
| One line removed | 71 of 120 |

A change of 8,000 new Python files (656,000 lines) takes 24 seconds.

`--compare` was tried on four pairs, such as the MySQL and PostgreSQL stores of memos (195 and 189 functions: 68 equal, 113 different in places). We read samples of the output; there is no count of wrong pairs.

## Limits

- Functions under about 60 tokens (roughly 8 lines) are not reported. `--min-tokens 40` finds shorter ones and more noise.
- A copy with other names is reported from about 90 tokens on, and only while 60% of its tokens are still the same text. When nearly every variable was renamed, nothing is said. `--compare` has the same gap for functions whose own names differ: they then stand under "only in".
- Tables, option lists, markup, imports, tests, generated files, examples, and benchmarks are left out. A copy that consists mostly of such code is missed.
- Two functions that do the same thing in different ways are not found. Only the index helps there.
- `--compare` pairs functions by name, then by similar code. A function that was split in two on one side shows as "different" and "only in".
- A piece of code that stands in more than eight places is compared by its exact text only, so a renamed copy of such code is missed.
- Languages: Python, JavaScript, TypeScript, Go, Rust, Java, Kotlin, C#, Ruby, PHP, Swift, Solidity, Scala, Dart, C, and C++. Code inside `.vue`, `.svelte`, and notebook files is not read.

## Remember

> Read the list before you write the helper. Afterwards, ask of every copy: if one has a bug, who will remember the other?
