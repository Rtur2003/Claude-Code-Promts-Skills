#!/usr/bin/env bash
# PreToolUse and PreSkillShellCommand hook (matcher: Bash|PowerShell).
# Denies commands that would wipe a disk, home, or system directory, and asks before commands
# that are hard to undo (force-push, reset --hard, terraform destroy, publish, curl | bash).
# Needs only bash and awk. A command with no risky word exits without starting awk.
# If awk fails, the script exits 2, which blocks the call: this guard fails closed.

# bash reads a pipe byte by byte, which takes many seconds for a large file on Windows, so `cat` reads a long rest.
if IFS= read -r -d '' -n 8192 payload; then payload+="$(cat)" || exit 2; fi
shopt -s nocasematch
# Beginnings of words. A command is only read closely when one of them occurs, or when quotes or
# backslashes stand inside a word: r""m is rm.
risky='(^|[^a-z]|\\[nrt])(rm|ri|rd|del|erase|remove|unlink|git|drop|truncate|update|destroy|mkfs|mke2fs|wipe|blkdiscard|format|clear-disk|initialize-disk|parted|sgdisk|cryptsetup|nvme|mdadm|diskutil|dd|shred|prune|purge|down|volume|(un)?publish|upload|push|yank|submit|release|deploy|chmod|chown|chgrp|find|rb|terminate|schedule-key|uninstall|disable|reset|flush|fresh|refresh|clean|dev/|curl|wget|iex|irm|iwr|invoke-|auto-approve|pulumi|cdk|accept-data-loss|shadow|replace|send|broadcast|resume|transfer|burn|write[-_]protect|read[-_]protect|set[-_]flash|efuse|avrdude|crontab|merge|visibility|rsync|fastboot|nrfjprog|vercel|stop|mutation|mv|move-item|(lv|vg|pv)remove|userdel)|[a-z](\\"|`|'\''|\\\\(\\n)?)+[a-z]'
[[ $payload =~ $risky ]] || exit 0

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
printf '%s' "$payload" | LC_ALL=C awk -f "$lib/json-fields.awk" -f "$lib/shell-text.awk" -f "$lib/shell-scan.awk" \
  -f "$lib/irreversible.awk" -f "$lib/irreversible-rules.awk" -f "$lib/guard-main.awk" || {
  echo "The irreversible-command guard could not run (awk failed), so the command was blocked." >&2
  exit 2
}
