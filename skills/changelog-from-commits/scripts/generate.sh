#!/usr/bin/env bash
# Deterministic changelog generation from Conventional Commits. Needs git and awk.
# Usage: generate.sh [from-ref] [to-ref]
#   from-ref defaults to the most recent tag, or the whole history if there are no tags
#   to-ref   defaults to HEAD
# Exit code: 0 = printed (or nothing in range), 2 = not a repository or unknown ref.
set -euo pipefail

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "error: not a git repository" >&2; exit 2; }

to="${2:-HEAD}"
from="${1:-$(git describe --tags --abbrev=0 "$to^" 2>/dev/null || true)}"
for ref in ${from:+"$from"} "$to"; do
  git rev-parse --verify --quiet "$ref^{commit}" >/dev/null || { echo "error: unknown ref '$ref'" >&2; exit 2; }
done
range="${from:+$from..}$to"

# One record per commit, fields separated by control characters that cannot occur in a subject.
git log "$range" --no-merges --pretty=format:'%x1e%h%x1f%s%x1f%b' | LC_ALL=C awk -v range="$range" '
  BEGIN {
    RS = "\036"; FS = "\037"
    n = split("feat fix perf refactor docs test build ci style revert chore other", order, " ")
    split("Features|Fixes|Performance|Refactoring|Documentation|Tests|Build|CI|Style|Reverts|Chore|Other", titles, "|")
    for (i = 1; i <= n; i++) title[order[i]] = titles[i]
  }
  NF >= 2 {
    hash = $1; subject = $2; body = $3
    type = "other"; scope = ""; text = subject
    breaking = (("\n" body) ~ /\nBREAKING[ -]CHANGE: /)
    # type(scope)!: subject
    if (match(subject, /^[A-Za-z]+(\([^)]+\))?!?: */)) {
      head = substr(subject, 1, RLENGTH)
      name = tolower(head); sub(/[^a-z].*/, "", name)
      if (name in title) {
        type = name; text = substr(subject, RLENGTH + 1)
        if (match(head, /\([^)]+\)/)) scope = substr(head, RSTART + 1, RLENGTH - 2)
        if (head ~ /!: *$/) breaking = 1
      }
    }
    if (breaking) breaks = breaks "- " subject " (" hash ")\n"
    entries[type] = entries[type] "- " (scope != "" ? "**" scope ":** " : "") text " (" hash ")\n"
    total++
  }
  END {
    if (!total) { print "No commits in range " range > "/dev/stderr"; exit 0 }
    if (breaks != "") print "## BREAKING CHANGES\n\n" breaks
    for (i = 1; i <= n; i++) if (entries[order[i]] != "") print "### " title[order[i]] "\n\n" entries[order[i]]
  }'
