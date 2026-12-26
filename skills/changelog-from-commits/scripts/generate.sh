#!/usr/bin/env bash
# Deterministic changelog generation from Conventional Commits. Needs git and awk.
# Usage: generate.sh [from-ref] [to-ref]
#   from-ref defaults to the last release tag before to-ref (v1.2.3, pkg-1.2.3; not v2-rc or nightly),
#            or the whole history if there is none. The choice is printed on stderr.
#   to-ref   defaults to HEAD
# Exit code: 0 = printed (or nothing in range), 2 = not a repository, unknown ref, or history that is cut off.
set -euo pipefail

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "error: not a git repository" >&2; exit 2; }

to="${2:-HEAD}"
git rev-parse --verify --quiet "$to^{commit}" >/dev/null || { echo "error: unknown ref '$to'" >&2; exit 2; }

from="${1:-}"
if [ -n "$from" ]; then
  git rev-parse --verify --quiet "$from^{commit}" >/dev/null || { echo "error: unknown ref '$from'" >&2; exit 2; }
else
  # Walk back over tags that do not name a finished release, such as v2-rc or nightly.
  release='(^|[^0-9.])v?[0-9]+(\.[0-9]+)+(\+[0-9A-Za-z.-]+)?$|^v?[0-9]+$'
  excluded=() skipped=""
  while tag="$(git describe --tags --abbrev=0 ${excluded[@]+"${excluded[@]}"} "$to^" 2>/dev/null)"; do
    if [[ "$tag" =~ $release ]]; then from="$tag"; break; fi
    excluded+=("--exclude=$tag")
    skipped="${skipped:+$skipped, }$tag"
    [ "${#excluded[@]}" -lt 200 ] || break
  done
  if [ -n "$from" ]; then
    echo "range: $from..$to, from the last release tag${skipped:+ (skipped, because they are not finished releases: $skipped)}" >&2
  else
    echo "range: the whole history of $to, because it has no release tag${skipped:+ (skipped: $skipped)}. Pass a from-ref to change that" >&2
  fi
fi
range="${from:+$from..}$to"

# In a shallow clone the oldest commit it has is not the oldest one there is.
if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
  edge="$(git rev-parse --git-path shallow)"
  if git rev-list "$range" | grep -qxFf "$edge"; then
    echo "error: this is a shallow clone and $range reaches the point where its history is cut off, so commits would be missing. Run: git fetch --unshallow --tags" >&2
    exit 2
  fi
fi

# One record per commit, fields separated by control characters that cannot occur in a subject.
git -c log.showSignature=false log "$range" --no-merges --pretty=format:'%x1e%h%x1f%s%x1f%b' | LC_ALL=C awk -v range="$range" '
  # The text of every BREAKING CHANGE footer, as indented lines below the entry. It ends at the next trailer.
  function explanation(body,    line, count, i, inside, text) {
    count = split(body, line, "\n"); inside = 0; text = ""
    for (i = 1; i <= count; i++) {
      sub(/\r$/, "", line[i])
      if (line[i] ~ /^BREAKING[ -]CHANGES?:/) { inside = 1; sub(/^BREAKING[ -]CHANGES?: */, "", line[i]) }
      else if (line[i] ~ /^([A-Za-z]+-[A-Za-z-]+|[Cc]c|[Rr]efs?|[Cc]lose[sd]?|[Ff]ix(e[sd])?|[Rr]esolve[sd]?|[Ss]ee)(: | #)/) inside = 0
      sub(/^[ \t]+/, "", line[i])
      if (inside && line[i] != "") text = text "  " line[i] "\n"
    }
    return text
  }
  BEGIN {
    RS = "\036"; FS = "\037"
    n = split("feat fix perf refactor docs test build ci style revert chore other", order, " ")
    split("Features|Fixes|Performance|Refactoring|Documentation|Tests|Build|CI|Style|Reverts|Chore|Other", titles, "|")
    for (i = 1; i <= n; i++) title[order[i]] = titles[i]
  }
  NF >= 2 {
    hash = $1; subject = $2; body = $3
    type = "other"; scope = ""; text = subject
    breaking = (("\n" body) ~ /\nBREAKING[ -]CHANGES?:/)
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
    else if (subject ~ /^Revert "/) type = "revert"  # the subject that git revert writes
    mark = hash
    if (type == "revert" && match(body, /This reverts commit [0-9a-f]+/))
      mark = hash ", reverts " substr(body, RSTART + 20, length(hash) < RLENGTH - 20 ? length(hash) : RLENGTH - 20)
    if (breaking) breaks = breaks "- " subject " (" hash ")\n" explanation(body)
    entries[type] = entries[type] "- " (scope != "" ? "**" scope ":** " : "") text " (" mark ")\n"
    total++
  }
  END {
    if (!total) { print "No commits in range " range > "/dev/stderr"; exit 0 }
    if (breaks != "") print "## BREAKING CHANGES\n\n" breaks
    for (i = 1; i <= n; i++) if (entries[order[i]] != "") print "### " title[order[i]] "\n\n" entries[order[i]]
  }'
