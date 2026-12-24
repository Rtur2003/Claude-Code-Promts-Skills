# Start here

Pick your field, install one or two plugins, and type the first command. You need [Claude Code](https://code.claude.com/docs/en/setup) and Python 3.10 or newer. For another tool, see [install.md](install.md).

Everybody starts with the core plugin. Open Claude Code in your project folder and type:

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
```

If Claude Code then asks for `/reload-plugins`, type that too.

Now add the pack for your field, for example `/plugin install apei-web@claude-code-prompts`.

## If you write software

| You work on | Install | Type first |
|---|---|---|
| Anything, with Claude writing part of it | `apei` | `/apei:diff-integrity` shows whether tests or checks were weakened to get to green |
| Tests, reviews, releases | `apei-quality` | `/apei-quality:mutation-check` breaks your code on purpose and shows which breaks no test notices |
| Databases, APIs, logins | `apei-backend` | `/apei-backend:migration-check` finds migrations that would lock a table |
| Websites and web apps | `apei-web` | `/apei-web:a11y-check` finds what keeps people from using the page |
| Pipelines, cloud, containers | `apei-infra` | `/apei-infra:workflow-audit` finds GitHub workflows that a stranger can take over |
| Mobile, desktop, games, firmware, smart contracts | `apei-apps` | `/apei-apps:mobile-release` finds settings that lead to a store rejection |
| Programs that use Claude, or a team setup | `apei-ai` | `/apei-ai:claude-api-scan` finds calls that current models refuse |

## If you do not write software

You do not need a terminal. The [Claude desktop app](https://code.claude.com/docs/en/desktop-quickstart) has a **Code** tab that is Claude Code with windows and buttons. It needs a paid Claude plan.

1. Put a copy of your files in a folder of their own, and open that folder in the Code tab.
2. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/). The checks do not run without it. Windows does not come with it, and a Mac may have an older one. On a company computer, ask your IT department.
3. Install the core and one pack, as shown above. If the app does not accept these lines, look under **+** next to the message box, then **Plugins**. We have tried the installation only in the terminal, not in the app.
4. Ask in your own words. The commands in brackets are for when you want one certain check.

| You work with | Install | Say or type first |
|---|---|---|
| Spreadsheets, invoices, budgets | `apei-office` | "Check budget.xlsx for numbers typed over a formula" (`/apei-office:workbook-check`) |
| Slide decks | `apei-office` | "Do the numbers in this deck agree?" (`/apei-office:deck-check`) |
| Contracts and long documents | `apei-office` | "What changed between these two versions?" (`/apei-office:document-diff`) |
| Data, surveys, experiments | `apei-data` | "Is anything wrong with this table?" (`/apei-data:table-check`) |
| Subtitles and their translations | `apei-research` | "Is anything missing in the German subtitles?" (`/apei-research:caption-check`) |
| Articles, theses, teaching | `apei-research` | "Do these references exist?" (`/apei-research:reference-check`) |

These checks read your files on your computer and change nothing. What Claude reads goes to the model, as with everything you show it. `reference-check` and `dependency-check` also ask public registries. We have not yet been able to run `reference-check` against the real ones, so look up by hand what it calls missing.

## What to know on the first day

- **Exit code 2 means "not checked".** It is never a pass. The report says what is missing.
- **The safety hooks of `apei` are on after the install.** They ask you before a command that throws work away, such as `git reset --hard` or `terraform destroy`, refuse the worst, such as `rm -rf /`, and block writing credentials into files. When Claude finishes, one more looks for tests that were switched off and tells you; it blocks nothing unless you set `integrity_gate` to `on`. Two others are off until you switch them on in `/plugin`: one protects secret files from being read, one asks for proof before Claude says it is done.
- **Something does not work?** Type `/apei:setup-audit`, then look at [troubleshooting.md](troubleshooting.md).
- **Is it any good?** [evidence-status.md](evidence-status.md) shows what was measured, on what, and what was not.
- **Everything at once** is `apei-all`. It takes space in each session, so read [context-cost.md](context-cost.md) first.
- **Another tool may fit better.** [other-tools.md](other-tools.md) says when, field by field, and where to go for what we do not cover.
- **Bigger jobs**, such as a review by many agents, are in [workflows.md](workflows.md). They use more tokens.
