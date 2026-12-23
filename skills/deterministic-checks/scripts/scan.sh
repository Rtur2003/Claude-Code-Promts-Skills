#!/usr/bin/env bash
# Language-agnostic, zero-model-cost repository scan. Needs bash, awk, and find (git optional).
# Usage: scan.sh [path]      Exit code: 0 = clean, 1 = findings, 2 = could not scan.
#
# SCAN_NO_GIT=1      walk the filesystem even inside a git repository
# SCAN_EXCLUDE=regex skip paths matching this extended regular expression
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${1:-.}" 2>/dev/null || { echo "error: cannot open directory '${1:-.}'" >&2; exit 2; }
export LC_ALL=C

list_files() {
  if [ "${SCAN_NO_GIT:-0}" != "1" ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git -c core.quotepath=off ls-files --cached --others --exclude-standard
  else
    find . \( -name node_modules -o -name .git -o -name dist -o -name build -o -name vendor \
      -o -name .venv -o -name __pycache__ -o -path '*/.claude/worktrees' \) -prune -o -type f -print
  fi
}

# This skill's own scripts contain the patterns they look for.
skip='(^|/)deterministic-checks/scripts/'
[ -z "${SCAN_EXCLUDE:-}" ] || skip="$skip|$SCAN_EXCLUDE"

files=()
while IFS= read -r path; do
  [[ $path =~ $skip ]] && continue
  [ -f "$path" ] && files+=("./${path#./}")
done < <(list_files | sort -u)

if [ "${#files[@]}" -eq 0 ]; then
  echo "error: no files to scan under $(pwd)" >&2
  exit 2
fi

text=0
shopt -s nocasematch
for path in "${files[@]}"; do
  [[ $path =~ \.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tgz|jar|exe|dll|so|dylib|woff2?|ttf|eot|mp4|mov|mp3|wasm|sqlite|db)$ ]] || text=$((text + 1))
done
shopt -u nocasematch

stop() { echo "error: could not scan ($1); nothing here is known to be clean" >&2; exit 2; }

# NUL-separated so names with spaces are scanned, and batched so there is no process per file.
findings="$(printf '%s\0' "${files[@]}" | xargs -0 awk -f "$here/secrets.awk" -f "$here/scan.awk")" || stop "awk failed"
large="$(printf '%s\0' "${files[@]}" | xargs -0 sh -c 'find "$@" -maxdepth 0 -size +5242880c' _ |
  awk '!/(\.lock|-lock\.(json|yaml)|\.min\.js|\/bun\.lockb|\/go\.sum|\/npm-shrinkwrap\.json)$/ { print "LARGE FILE (over 5 MB)\t" $0 }')" || stop "find failed"

# UTF-16 text has a NUL in every ASCII character. It is rare, so each file gets its own pass.
utf16="$(printf '%s\n' "$findings" | awk -F '\t' '$1 == "UTF16" { print $2 }')"
findings="$(printf '%s\n' "$findings" "$large" | awk -F '\t' 'NF && $1 != "UTF16"')"
while IFS= read -r path; do
  [ -n "$path" ] || continue
  more="$(tr -d '\000\376\377' < "$path" | awk -v shown="$path" -f "$here/secrets.awk" -f "$here/scan.awk")" || stop "$path"
  findings="$findings${more:+
$more}"
done <<< "$utf16"

if [ -z "$findings" ]; then
  [ "$text" -gt 0 ] || stop "only binary files here"
  binary=$((${#files[@]} - text))
  echo "clean: $text files, no conflict markers, credentials, debug leftovers, untracked TODOs, or oversized files$([ "$binary" -eq 0 ] || echo " ($binary binary file(s) checked for size only)")"
  exit 0
fi

printf '%s\n' "$findings" | awk NF | sort | awk -F '\t' '
  $1 != last { if (NR > 1) print ""; print $1 ":"; last = $1 }
  { print "  " substr($2, 3) }'
exit 1
