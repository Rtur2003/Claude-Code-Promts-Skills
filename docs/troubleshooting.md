# Troubleshooting

## Start with the doctor

```text
/apei:setup-audit
```

It reads your Claude Code setup and reports what silently does nothing: hooks that never fire, permission rules that match nothing, scripts that are missing. It changes nothing. For problems with loading, run these in a shell:

```bash
claude plugin list               # is it installed and enabled, and is there an error?
claude plugin details apei       # which skills, agents, and hooks does Claude Code see?
claude --debug                   # start a session that writes a debug log
```

## Common problems

| What you see | Reason | What to do |
|---|---|---|
| `/apei:...` is unknown after the install | The session has not loaded the plugin | `/reload-plugins`, or start a new session |
| Skill not found, or a pack is missing | Each pack is its own plugin | `/plugin install apei-web@claude-code-prompts` |
| Claude does not use a skill by itself | The skill list is full and its description was dropped ([why](context-cost.md)) | Type the command, remove packs you do not need, or raise `skillListingBudgetFraction` |
| Nothing new after an update | The version did not go up, or the session is old | `claude plugin marketplace update claude-code-prompts`, `claude plugin update <name>@claude-code-prompts`, then `/reload-plugins` |
| `apei-web is still required by apei-all` | The bundle needs its parts | Uninstall `apei-all`, then install the packs you want |
| `python3: command not found` | See the Windows part below | Use `python`, or install Python 3.10 or newer |
| Exit code 2 | Something was not checked. The last lines say what | Fix the reason, or name the file. Do not count it as a pass |
| "diff-integrity: the uncommitted change holds something ..." after an answer | The integrity gate found a skipped test, a removed assertion, or a check that can no longer fail | Ask Claude about it. Each finding is shown once. To stop these notices, set `integrity_gate` to `off` in `/config` |
| "diff-integrity: the change could not be judged in 8 seconds" after an answer | The change is very large or the disk is slow, so the integrity gate gave up. Nothing was found and nothing was ruled out | Run `/apei:diff-integrity`, which has no time limit |
| A harmless command is stopped | A safety hook matched it | Read the message. If it is wrong, run the command yourself in a terminal and [open an issue](https://github.com/Rtur2003/Claude-Code-Promts-Skills/issues) with the command |
| Workflow commands are missing | Dynamic workflows are switched off | See [workflows.md](workflows.md#before-the-first-run) |

The messages of Claude Code itself are explained in [its own guide](https://code.claude.com/docs/en/plugins/troubleshooting).

## Windows

The tests run on Windows, and three things are different there.

**Python.** The command is often `python`, not `python3`. Each skill says so next to its command. If `python3` opens the Microsoft Store, that is a placeholder by Windows: install Python from [python.org](https://www.python.org/downloads/windows/), or switch the placeholder off under "App execution aliases". Check with `python --version`.

**Git Bash.** The hooks and `deterministic-checks` are Bash scripts, and Git Bash is optional in Claude Code. Install [Git for Windows](https://git-scm.com/downloads/win); Claude Code finds its Bash by itself. If it does not, set the path ([docs](https://code.claude.com/docs/en/setup)):

```json
{ "env": { "CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe" } }
```

Without Git Bash, Claude Code starts hooks in PowerShell ([docs](https://code.claude.com/docs/en/hooks#exec-form-and-shell-form)). There the three guards run a small PowerShell script, `hooks/scripts/without-bash.ps1`, and say so once per session:

| | With Git Bash | Without it |
|---|---|---|
| Irreversible commands | Reads quotes, variables, `cd`, and nested shells; refuses or asks | Looks for the plain spelling of the worst cases, such as `Remove-Item -Recurse C:\` or `git reset --hard`, and asks |
| Credentials in files | Nearly 100 formats, connection strings, random values | The keys of eight common vendors and private keys, and asks |
| Reading secrets (off by default) | All files listed in [SECURITY.md](../SECURITY.md) | The most common ones |
| The two gates | Work | Do nothing |

Ordinary commands go through either way. If a guard cannot run at all, it still blocks the call, so that a broken guard does not look like a working one. That happens when a company policy forbids unsigned PowerShell scripts, or on Linux without bash. If every command is blocked right after the install, check this first: install Git for Windows, or disable `apei` and use the packs, which have no hooks.

**Line endings.** A Bash or awk script with Windows line endings fails with messages such as `$'\r': command not found`. The repository sets Unix endings for them in `.gitattributes`. If you copied the files another way, for example from an editor or a ZIP tool that converts text, get them again with git, or run `sed -i 's/\r$//' <file>` in Git Bash.

## Reset everything

```bash
claude plugin marketplace remove claude-code-prompts
```

This removes all APEI plugins with their options and saved data. Then [install](install.md) again.

## Report a problem

Open an issue with the output of `claude --version`, `python3 --version`, `claude plugin list`, and the command that failed. Look through the output first and take out names and paths that you do not want to be public.
