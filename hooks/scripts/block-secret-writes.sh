#!/usr/bin/env bash
# PreToolUse hook (matcher: Write|Edit|NotebookEdit).
# Denies new content that contains a live-looking credential. Only the text being written
# is inspected, so an edit that removes a leaked key is allowed. Needs only bash and awk.
case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
LC_ALL=C awk -f "$lib/json-fields.awk" -f "$lib/secrets.awk" -f "$lib/secrets-main.awk" || {
  echo "The credential guard could not run (awk failed), so the write was blocked." >&2
  exit 2
}
