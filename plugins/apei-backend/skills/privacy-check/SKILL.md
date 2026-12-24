---
name: privacy-check
description: Finds passwords, tokens, and personal data written to logs, plus new trackers, analytics SDKs, outside hosts, and personal database columns that a change brings in. Use when code logs a user or request, when a change adds analytics or a third-party service, or when asked about GDPR, privacy, or data that leaves the app.
argument-hint: "[--base main | files]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_privacy.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_privacy.py" *)
---

# Privacy check

Personal data rarely leaks through the database. It leaks through a debug line that prints the user, and through a script tag that sends every page view to another company. Both look harmless in a review. This script lists them, by variable name and place, and never prints a value.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_privacy.py" --base main     # what this branch adds; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_privacy.py"                 # the whole project: log calls, and an inventory of trackers
python3 "${CLAUDE_SKILL_DIR}/scripts/check_privacy.py" src/signup.ts   # one file
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something was not checked. Tests, documentation, and vendored code are left out unless you name the file.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `credential-in-log` | HIGH | A password, token, key, cookie, or one-time code is an argument of a log call. MEDIUM for `console.log` in a script or seed file |
| `personal-data-in-log` | MEDIUM | An e-mail address, phone number, name, birth date, IP address, or similar is logged |
| `whole-object-in-log` | MEDIUM | A whole request, its headers or body, or a whole user record is logged. Headers hold the session cookie |
| `tracker`, `tracker-sdk` | MEDIUM when new, LOW in the inventory | A known analytics, advertising, session-recording, or error-tracking service |
| `new-outbound-host` | LOW | With `--base`: a host that appeared nowhere in the repository before |
| `personal-column` | LOW | With `--base`: a new column for personal data, and nothing in the change mentions retention or deletion |

Languages for log calls: Python, JavaScript and TypeScript (also Vue, Svelte, Astro), Go, Java, Kotlin, Ruby, PHP, C#. A value that passes through a function named like `mask`, `redact`, or `hash`, or is only compared or measured, is not reported.

## Act on the findings

1. **A credential in a log**: remove it, then find out whether that line ever ran in production. If it did, the value has to be replaced and the old log entries deleted. Fixing the code alone leaves the secret in the log store and its backups.
2. **Personal data in a log**: log the internal id. If support really needs the address, mask it (`m***@example.com`) or write it to an audit log with its own access rules and a short lifetime.
3. **A whole object**: log named fields. `console.log(user)` prints fields that someone adds next year.
4. **A new service**: ask four questions before the merge. What exactly is sent? Is the privacy notice up to date? Does it start before consent where consent is needed? Is there a contract with the provider? The answers are the user's or their lawyer's to give, not yours.
5. **A new personal column**: name how long it is kept, and add it to the account deletion and data export code in the same change.

A finding that is accepted stays visible with its reason: `# apei-allow: audit log, 30 days, access for two people`.

## Traps

- **A redaction list in the logger works by key name.** `logger.info("login " + email)` and `logger.info({ body: req.body })` pass straight through it.
- **Error trackers receive more than the error.** Many attach request headers, the user, and local variables. Read the setting for sending personal data before you add the SDK.
- **Session recorders copy what people type** unless inputs are masked.
- **An IP address and a device id are personal data** under the GDPR, not only names.
- **Query strings end up in access logs**, so a token or an e-mail address in a URL is logged without any log call.
- **Log level is no protection.** Debug lines run in production as soon as someone looks for a bug.
- OWASP lists [what should not be logged](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#data-to-exclude): session ids, tokens, passwords, connection strings, keys, payment data, and sensitive personal data.

## Measured

24 December 2026, with the rules as they are now:

- 114 public projects used for tuning, 26,594 files, most of them AI tools full of tokens: 5 HIGH, one in a test case and four in an example that shows the mistake on purpose, and 16 MEDIUM.
- 90 public Go projects found by a search for web apps, APIs, and command line tools, 4,125 files. The first run gave 27 HIGH. I read all: 18 are right, such as a login handler that logs the password. 3 were names of an action or an error (`HashPassword`) and are fixed. 6 stay wrong: one chat server calls the id of a message `cookie`. `fmt.Println` and `r.Header`, new in this version, brought 3 of the 27 HIGH, all right, and 6 MEDIUM.

Older counts were removed because they could not be repeated. PHP and Ruby were only tested on made-up lines.

## Limits

- In Go, `fmt.Println` counts as a log on a server. In a command (`package main`, `cmd/`, cobra) it answers its user, so a credential there is MEDIUM. `fmt.Fprintf(w, ...)` is the response, not a log.
- A variable that holds the name of a setting, such as `apiKey`, looks like the key itself.
- It goes by names. `x` that holds a password is not found, and `email` that holds a template is reported. A name such as `github_token` or `cardToken` counts as a credential; bare `token`, `next_token`, `max_token`, and other words of parsers, language models, and paging do not.
- It sees the log call, not what the logger does. If your logger masks a field, say so with `apei-allow`.
- It does not follow a value through functions, and it does not read exceptions whose text contains data.
- The list of trackers is a list: a new or self-hosted service shows up only as a new host.
- Hosts are searched in added lines only. A host that is put together from variables is not found.
- This is not legal advice, and a clean result is not compliance.
- For data flow through functions use a scanner such as CodeQL or Semgrep.

## Remember

> Logs live longer and travel further than the database. Write down ids, not people.
