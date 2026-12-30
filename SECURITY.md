# Security

## Reporting a problem

Use **Security → Report a vulnerability** on the GitHub repository. If that button is not available, open an issue that says you have a security report, without the details, and a maintainer will arrange a private channel.

Bypasses and false alarms of the safety hooks are welcome as ordinary issues. Include the exact command and what the hook decided. Replace real names, hosts, and keys first.

## What the hooks do

| Hook | When it runs | Default | What it decides |
|---|---|---|---|
| `block-destructive-commands.sh` | Before a Bash or PowerShell command, and before a command that a skill runs while it loads | on | Denies what would wipe a disk, a home folder, or a system folder. Asks before what is hard to undo |
| `block-secret-writes.sh` | Before Write, Edit, NotebookEdit, and before a shell command that writes a file | on | Denies a write that holds a live-looking credential |
| `block-secret-reads.sh` | Before Read, Grep, and shell commands that print a file | off, option `guard_secret_reads` | Denies printing `.env` files, private keys, and the stored logins of command-line tools |
| `integrity-gate.sh` | When Claude wants to finish | `observe`, option `integrity_gate` | Looks in the change for skipped tests, removed assertions, and checks that can no longer fail. `observe` shows a serious finding to you once. `on` sends Claude back once to repair or explain it. `off` does nothing |
| `proof-gate.sh` | After edits and commands, and when Claude wants to finish | off, option `proof_gate` | Sends Claude back once when no passing check covers the edited code |

They catch accidents: a wrong path in `rm -rf`, a force-push, a key pasted into a source file. They are **not a sandbox**. They read text, so whoever wants to get around them can. For code you do not trust, use Claude Code's [sandboxing](https://code.claude.com/docs/en/sandboxing) or a container, and give the session credentials that cannot reach production.

The first three fail closed: when awk is missing or stops, the call is blocked. The two gates fail open. On Windows without Git Bash the first three run a [reduced check](docs/troubleshooting.md#windows), and the gates do nothing.

**Why the integrity gate is on in `observe` mode.** It is silent unless the check has a HIGH finding, it never changes what Claude does, and it says each finding once. We replayed 550 public commits of five projects (Astro, FastAPI, Flask, pytest, Vite) on 24 December 2026, each as if it were the uncommitted change: it spoke for 8 of them, each time about removed assertions. The check took 0.2 seconds in the middle and 0.9 at most. It has 8 seconds for everything; about 6,300 changed lines took 3 on an older Windows computer. When that is not enough, it tells you once that nobody looked, and waits half an hour before the next try. Outside a git repository no process starts.

## What Claude Code already does, and what this adds

Checked against the [permission modes page](https://code.claude.com/docs/en/permission-modes) on 23 December 2026.

[Auto mode](https://code.claude.com/docs/en/permission-modes#what-the-classifier-blocks-by-default) has a model review commands before they run. By default it blocks `curl | bash`, force-pushes, `git reset --hard`, `git clean -fd`, `terraform destroy`, production deploys and migrations, and commits that would send secrets outside the repository, among others. In every mode, Claude Code itself refuses to auto-approve an `rm` of a critical path.

These hooks add:

- **The same answer every time, in every permission mode**, including `acceptEdits` and `bypassPermissions`, on cloud providers and gateways, and under an allow rule that is too wide, such as `Bash(git *)`. No model is involved.
- **Commands that a skill injects while it loads** (`PreSkillShellCommand`). This needs Claude Code 2.1.332 or later. Older versions ignore the entry and run such commands unchecked; the other hooks keep working (tested with 2.1.295 and 2.1.331).
- **Cases that are easy to miss in the command text**: `git clean --f`, `for d in /etc /usr; do rm -rf "$d"; done`, `~/{Documents,Desktop}`, `find ... -exec rm`, `alembic downgrade`, `--accept-data-loss`, `cast send`, `espefuse burn-efuse`.
- **The folder that Claude works in**: `rm -rf /full/path/to/project`, `rm -rf ../project`, and `cd .. && rm -rf project` are asked about, because the event says where the command starts.
- **A key in a file before it is committed**, not only when it leaves the machine.

They also cost something. In auto mode a hook's "ask" [goes to you instead of the classifier](https://code.claude.com/docs/en/hooks#pretooluse-decision-control), so you are asked even about a command that you named yourself. In a `claude -p` run where nobody can answer, "ask" means that the command does not run.

## Known gaps

### Destructive commands

It judges the text of one command. It follows quotes, heredocs, `$(...)`, pipes, `cd`, brace lists, and values assigned in the same command. For a recursive delete it also compares the target with the current folder and the project folder. It does not see:

- **Values from elsewhere**: `rm -rf "$DIR"` where `DIR` was set earlier, comes from a file, or is computed; aliases, functions, and arrays built in a loop.
- **Folders reached another way**: a link that points to the project, another spelling of the path on a disk that ignores case, or a glob in the middle of a path that is expanded from elsewhere. Other projects next to yours are not protected either: `rm -rf ../other-project` runs.
- **Words built at run time**: `r""m` and `r\m` are read as `rm`, but `$(echo rm)`, `r$@m`, and `/bin/r?` are not.
- **What a script does**: `./clean.sh`, a Makefile target, an npm script, `psql -f file.sql`. For `python -c`, `node -e`, and code in a heredoc it finds deletes and shell calls with a literal argument only.
- **Encoded commands**: `base64 -d | sh`, `powershell -EncodedCommand`.
- **Containers**: deletes inside `docker exec` and `docker run` are allowed, although a bind mount can reach your files.
- **What the target holds**: `git worktree remove` without `--force` still deletes ignored files such as build output or a local `.env`. `vercel env pull --yes` asks whether or not the file exists.
- **Common commands that can also hurt**: `aws s3 sync --delete`, `kubectl delete deployment`, `kubectl drain`, `truncate -s 0`, `docker rm -v`, `docker compose rm -v`, `redis-cli DEL` in a loop, `aws dynamodb delete-item`, a single `aws s3 rm`, `DROP VIEW`, `terraform apply plan.bin`, `git checkout -- one-file.ts`, and deploys such as `wrangler deploy` or `vercel --prod`.

It asks although the command may be fine for: a schema downgrade on a scratch database, `docker push` to a test registry, `rm -rf /usr/local/<name>`, and an installer that its vendor publishes as `curl | sh`. Cloud tools have many commands: for `aws` it asks for the deletes of databases, storage, networks, accounts, and services by name, for `gcloud` and `az` for every `delete`.

### Credentials

- It knows nearly 100 vendor prefixes, private keys, passwords in connection strings, Supabase `service_role` keys, Telegram bot and Azure client secrets, wallet phrases, and random literals of 20 or more characters under a name such as `API_SECRET`. It misses passwords that are words or short, and random values under a neutral name.
- A password in a connection string counts when the host is public. For a host that only a private network knows (`db`, `10.*`, `*.internal`, `*.svc`) it counts only when it was clearly generated: 12 or more mixed characters without words. `localhost` and `127.*` never count.
- The formats were compared with vendor documentation where it is public (Cloudflare, Doppler, GitLab, HashiCorp, Neon, Replicate, Sentry, Supabase, Tailscale, Telegram, Vercel). The others come from the formats that public scanners use.
- In a shell command it reads `echo`, `printf`, `cat` with a heredoc, `tee`, `sed -i`, `Set-Content`, `Add-Content`, and `Out-File`. A key that a program writes, or that comes out of a variable, is not seen.
- A `.env`, `.envrc`, `.dev.vars`, `.netrc`, shell profile, or `*.tfvars` file may hold a key when git ignores it. Outside a repository the hook asks.
- A key that was already in the replaced text is not reported again.

### Reading secrets

The option covers files by name. It does not see a program that prints its environment (`env`, `printenv`, `docker compose config`), a script that opens the file, `git show HEAD:.env`, or a folder-wide search that happens to match a line in one. A search that is limited to such files, as with the pattern `.env*`, is refused; `*.pem` is not, because it can be a public certificate. A `permissions.deny` rule for `Read(./.env)` is a good second layer.

### Proof gate

It recognizes test, build, lint, and type-check commands by name. It cannot tell whether a passing check covers the edit, and it does not see edits made with shell commands. A check that Claude Code moved to the background counts as unknown.

### Integrity gate

It runs [`diff-integrity`](skills/diff-integrity/SKILL.md) and has its limits. It judges the uncommitted change, also what was there before the session began. A commit is judged with it only when the session's own record shows that Claude made it and nothing else came after it. It stays silent during a merge or a rebase, in plan mode, while subagents still work, without Python 3.10, and when the check could not judge the change for another reason than time: silence is not a pass.

## What leaves your machine

Four scripts open a connection. Their hosts are listed under `network.hosts` in the plugin manifests, and a test compares the code, the manifests, and this table.

| Component | Network use |
|---|---|
| `dependency-check` | Package names, to the public registry of each ecosystem it finds: npm (registry.npmjs.org), PyPI (pypi.org), crates.io (index.crates.io), Go (proxy.golang.org), RubyGems (rubygems.org), Packagist (repo.packagist.org), NuGet (api.nuget.org), pub.dev, Hex (hex.pm), and Maven Central (repo1.maven.org). Names from a private registry are skipped, and `--list` prints the names without sending them |
| `dependency-check --osv` | Also names and exact versions, to api.osv.dev. Off by default |
| `capability-audit` | The repository name you pass, to api.github.com and codeload.github.com. With `--token-env`, also the token in that variable |
| `reference-check` (pack `apei-research`) | The identifiers in your reference list: DOIs to doi.org, api.crossref.org, and api.datacite.org, arXiv numbers to export.arxiv.org, PubMed numbers to eutils.ncbi.nlm.nih.gov, ISBNs to openlibrary.org, RFC numbers to `www.rfc-editor.org`. For a reference without an identifier, or a chapter that only has the one of its book, its author, title, and year, as a search at api.crossref.org; `--no-search` prevents that. `--list` shows what would be sent. `--mailto` sends the address you give to Crossref |
| `doc-link-audit`, only its separate script `request_links.py` | A request to each external link in your Markdown, so to hosts that no list can name. Off by default |
| Everything else, the hooks included | None of its own. Skills that run your project's commands, such as `prove-done --run`, `test-first`, and `mutation-check`, start programs that may use the network. The `research-verifier` agent opens web pages with Claude Code's own tools |

There is no telemetry. The proof gate keeps a list of edited file paths and check commands per session in the plugin's data folder on your machine. The integrity gate keeps checksums of the findings it has shown there, and no text. The hooks never print or store a credential.
