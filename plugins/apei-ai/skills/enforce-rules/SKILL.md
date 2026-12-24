---
name: enforce-rules
description: Sorts the rules in CLAUDE.md, AGENTS.md, and rule files into those a tool already enforces, those a linter, hook, or permission rule could enforce, dead commands, contradictions, and judgment. Use when Claude ignores CLAUDE.md, when the file is too long, or to turn a written rule into a check.
argument-hint: "[path] [--all] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" *)
---

# Enforce rules

A line in CLAUDE.md is a request. Claude Code treats these files as [context, not enforced configuration](https://code.claude.com/docs/en/memory), and every line competes with the others for attention. "Never use `any`" as a lint rule holds every time and costs nothing to read. This skill finds the lines that a tool can hold, helps to build the check, proves that it fires, and only then deletes the line.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py"                 # the project's instruction files
python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" --all           # also list what needs judgment and stays
python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" --base main     # only rules that this branch added
python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" --files docs/agents.md
python3 "${CLAUDE_SKILL_DIR}/scripts/sort_rules.py" --emit CLAUDE.md:12   # print a ready check for the rule on this line
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = sorted, 1 = a contradiction or a dead command (`--strict`: MEDIUM too), 2 = no instruction file, one could not be read, or `--emit` has no example. It reads the instruction files and the configuration of linters, formatters, hooks, permissions, and CI. It runs none of them.

## What the findings mean

| Finding | Meaning | What to do |
|---|---|---|
| `contradiction` (HIGH) | Two lines ask for opposite things | Ask which one holds, delete the other |
| `contradicts-config` (HIGH) | The line says single quotes, the formatter uses double, by its setting or by its default | The tool wins in practice. Decide, then delete the line |
| `dead-command` (HIGH) | `npm run lint` is written down, and no such script exists | Correct it. Agents try it, fail, and guess |
| `stale-path` (MEDIUM) | A named file or folder is gone | Correct or delete |
| `could-be-a-check` (MEDIUM for "never", "must", "always"; LOW otherwise) | A tool can hold this, and the message names the rule or setting | See below |
| `already-enforced` (LOW) | A configured tool or CI step does it, with the same value | Delete the line, or keep the part that the tool cannot know |
| `compare-with-config` (LOW) | A tool is about this, and the value could not be read, is another one, or is only mentioned | Look at both. Never delete the line on the name of the tool alone |
| `repeated-rule`, `copied-file` (LOW) | The same text stands elsewhere | Keep one. `CLAUDE.md` can consist of `@AGENTS.md` |

## Turn a line into a check

Take one line at a time, the most violated first.

`--emit` prints a ready example for a rule that a machine can decide: a permission rule, a setting for the linter or formatter that is there, or a hook with its script. It also says how to prove it and what it does not cover. Nothing is written. Without a line number it joins the examples of all rules into one file each.

1. **Pick the closest tool that is already there.** A rule in the existing ESLint or Ruff file beats a new script.

   | The rule is about | Check |
   |---|---|
   | Code style and content | Formatter or lint rule, in the pre-commit hook and in CI |
   | A command that Claude must not run | `deny` or `ask` in the `permissions` of `.claude/settings.json` |
   | Something to do after every edit | `PostToolUse` hook |
   | Something that must hold before Claude stops | `Stop` hook |
   | Behavior of the program | A test |

2. **Prove that it fires.** Write the violation on purpose, run the check, and keep the output: it must fail. Remove the violation, and it must pass. A check that was never seen to fail may be switched off, scoped to the wrong folder, or misspelled.
3. **Look at what it reports today.** If the existing code breaks the rule 200 times, tell the user. Start with changed files only, or with a warning, and do not fix 200 places on the side.
4. **Delete the line**, in the same commit as the check. If the reason is worth knowing, put it into the check's message, where it is read at the right moment.

Ask before you add a dependency, change a shared configuration, or edit a hook that runs on other people's machines.

## What stays in the file

Keep lines that say something the code does not show and no tool can decide: why a module exists, which of two patterns is the new one, what to ask before a schema change. `--all` lists them. A rule may also stay next to its check when a violation is expensive to undo and an early hint saves a whole attempt.

## Traps

- A permission rule matches [the text of the command](https://code.claude.com/docs/en/permissions). `Bash(git push --force *)` does not stop `git push -f`. For things that must not happen, take the credentials or the server permission away.
- A `deny` rule for `Read(./.env)` keeps the file from being read by Claude's file tools. It does not keep a key out of a commit; that needs a scanner.
- A formatter that rewrites a file after each edit can make the next edit fail. Format once at the end of the turn if that happens.
- "Already enforced" in a monorepo can mean one package. The message names the folder.

## Limits and better tools

- The script knows 47 topics by their usual wording, in English. A rule in other words ends up under judgment, and that is not a verdict on it.
- Indentation, quotes, semicolons, width, trailing commas, default exports, and the package manager are compared by value, with the defaults of Prettier, Biome, ESLint, Ruff, Black, gofmt, rustfmt, and EditorConfig. A preset or a computed configuration gives `compare-with-config`.
- For other topics it reads the text of configuration files. Rules from a shared preset are recognized only for common presets.
- An `--emit` hook searches text. It also finds the word in a comment or a string, and it does not see what a shell command writes.
- In a sparse checkout, commands are not compared, and it says so.
- For the length, structure, and tone of the file use the skill `setup-audit`; for conflicts between prompts `prompt-audit`.

## Measured

On 24 December 2026, on 118 public projects (11,828 rules): 3 HIGH, all true, each a command that does not exist. No line contradicted a formatter, and no two lines contradicted each other. 93 lines are enforced already, 33 need a comparison, and 266 could be a check. In a sample of 30 "already enforced", 25 were right; the others describe something instead of asking for it. `--emit` had an example for 76 rules in 38 of the projects. Read the lists as something to look through, not as a verdict.

## Remember

> If a machine can decide it, let the machine hold it. Keep the words for what only words can say.
