#!/usr/bin/env bash
# Opt-in. PreToolUse hook (matcher: Read|Grep|Bash|PowerShell).
# Stops Claude from reading files that hold live credentials into the conversation: .env files,
# private keys, and the login files of cloud and package tools. What was read cannot be taken back.
#
# Enable with the plugin option `guard_secret_reads`, or GUARD_SECRET_READS=1 when wiring it by hand.
case "${CLAUDE_PLUGIN_OPTION_GUARD_SECRET_READS:-${GUARD_SECRET_READS:-0}}" in 1|true|TRUE|yes|on) ;; *) exit 0 ;; esac

# bash reads a pipe byte by byte, which takes many seconds for a large file on Windows, so `cat` reads a long rest.
if IFS= read -r -d '' -n 8192 payload; then payload+="$(cat)" || exit 2; fi
shopt -s nocasematch
names='env|id_|\.dev\.vars|id_(rsa|dsa|ecdsa|ed25519)|\.(pem|key|ppk)|credentials|\.aws|gcloud|\.azure|\.kube|\.docker|netrc|npmrc|pypirc|hosts\.yml|vault-token|pgpass|service[-_]?account|\.ssh|\.gnupg|[a-z](\\"|`|'\''|\\\\(\\n)?)+[a-z]'
[[ $payload =~ $names ]] || exit 0

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
printf '%s' "$payload" | LC_ALL=C awk -f "$lib/json-fields.awk" -f "$lib/shell-text.awk" -f "$lib/shell-scan.awk" -f "$lib/secret-reads.awk" || {
  echo "The secret-read guard could not run (awk failed), so the call was blocked." >&2
  exit 2
}
