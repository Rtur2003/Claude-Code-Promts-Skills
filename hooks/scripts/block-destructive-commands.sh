#!/usr/bin/env bash
# PreToolUse hook (matcher: Bash|PowerShell).
# Denies commands that would wipe a disk, home, or system directory, and asks before
# commands that are hard to undo (force-push, reset --hard, terraform destroy, publish).
# Needs only bash and awk. A command with no risky word exits without starting awk.
# If awk fails, the script exits 2, which blocks the call: this guard fails closed.
IFS= read -r -d '' payload
shopt -s nocasematch
risky='(^|[^a-z]|\\[nrt])(rm|ri|rd|del|erase|remove-item|rmdir|rimraf|git|drop|truncate|delete|update|destroy|mkfs|wipefs|format|clear-disk|initialize-disk|parted|diskutil|dd|prune|down|volume|(un)?publish|upload|push|yank|chmod|chown|chgrp|find|rb|terminate-|schedule-key|uninstall|reset|flush|fresh|refresh|wipe|dev/)'
[[ $payload =~ $risky ]] || exit 0

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
printf '%s' "$payload" | LC_ALL=C awk -f "$lib/json-fields.awk" -f "$lib/shell-text.awk" -f "$lib/irreversible.awk" -f "$lib/guard-main.awk" || {
  echo "The irreversible-command guard could not run (awk failed), so the command was blocked." >&2
  exit 2
}
