# Security

## Reporting a problem

Use **Security → Report a vulnerability** on the GitHub repository. If that button is not available, open an issue that says you have a security report, without the details, and a maintainer will arrange a private channel.

Bypasses of the safety hooks are welcome as ordinary issues. Include the exact command and what the hook decided.

## What the hooks can and cannot do

The hooks in `hooks/scripts/` read a tool call and answer allow, ask, or deny. They catch accidents: a wrong path in `rm -rf`, a force-push, a key pasted into a source file.

They are **not a sandbox**. They read command text, so a command built at run time, hidden in a script file, or sent over `ssh` can get past them. For untrusted code use Claude Code's sandboxing or a container, and give the session credentials that cannot reach production.

### Known gaps

The destructive-command guard does not stop these. Each one either needs information the command text does not hold, or is too common in ordinary work to interrupt:

- Code in another language: `python -c`, `node -e`, `perl -e`, .NET calls such as `[IO.Directory]::Delete`, and scripts that contain the dangerous command.
- Values it cannot see: `rm -rf "$DIR"` where the variable holds `/`, `alias` and function names, SQL inside a file (`psql -f`, `psql < file`), and brace lists such as `/{usr,etc}`.
- File deletion inside a container. A bind mount can still reach your files.
- `rsync --delete`, `aws s3 sync --delete`, `kubectl drain`, `crontab -r`, `shred`, `truncate -s 0`, `sst remove`, `git push --prune`, `docker rm -v`, and `DROP VIEW`.
- `HUSKY=0` set by an earlier `export`, and `git config core.hooksPath` pointing at a folder other than `/dev/null`.

It asks more than strictly needed in two cases: `cd build && rm -rf *`, because it does not follow `cd`, and `find ~ -name ... -delete`.

The credential guard knows fixed prefixes such as `sk-ant-` and `ghp_`, and private keys. It does not see passwords, tokens without a prefix, or anything written with a shell command instead of the edit tools. A key that was already in the replaced text is not reported again.

The proof gate recognizes common test, build, lint, and type-check commands by name. It cannot tell whether a passing check covers the edit, and it does not see edits made with shell commands.

## What leaves your machine

| Component | Network use |
|---|---|
| Hooks, `diff-integrity`, `deterministic-checks`, `setup-audit`, `handoff`, `prove-done`, `test-first`, the audits | None. `prove-done --run` and `test-first` run your project's own commands, which may use the network |
| `dependency-check` | Package names, to registry.npmjs.org, pypi.org, and crates.io. Private scopes are skipped; `--list` shows the names first |
| `capability-audit` | The repository name you pass, to api.github.com |
| `doc-link-audit --check-external` | A request to each external link in your Markdown. Off by default |

There is no telemetry. The proof gate keeps a list of edited file paths and check commands per session in the plugin's data directory on your machine.
