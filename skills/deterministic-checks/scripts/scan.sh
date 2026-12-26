#!/usr/bin/env bash
# Language-agnostic, zero-model-cost repository scan. Needs bash, awk, and find (git optional).
# Usage: scan.sh [--format text|json|github|sarif] [path ...]     (a folder, or files)
# Exit code: 0 = clean, 1 = findings, 2 = could not scan.
#
# SCAN_NO_GIT=1      walk the filesystem even inside a git repository
# SCAN_EXCLUDE=regex skip paths matching this extended regular expression
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
format=text
while [ $# -gt 0 ]; do
  case "$1" in
    --format) format="${2:-}"; shift; [ $# -eq 0 ] || shift ;;
    --format=*) format="${1#--format=}"; shift ;;
    --) shift; break ;;
    -h|--help) sed -n '2,8s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) break ;;
  esac
done
case "$format" in text|json|github|sarif) ;; *) echo "error: unknown format '$format' (text, json, github, or sarif)" >&2; exit 2 ;; esac
# One folder is scanned from inside, so its files are reported relative to it. Otherwise every
# argument is read from here, and files keep the names they were given.
named_files=0
if [ $# -le 1 ] && { [ $# -eq 0 ] || [ -d "$1" ]; }; then
  cd -- "${1:-.}" 2>/dev/null || { echo "error: cannot open directory '${1:-.}'" >&2; exit 2; }
  set --
else
  for path in "$@"; do
    if [ -d "$path" ]; then continue; fi
    if [ -f "$path" ]; then named_files=1; continue; fi
    if [ -e "$path" ]; then echo "error: '$path' is not a regular file or a folder" >&2; else echo "error: no such file or folder: '$path'" >&2; fi
    exit 2
  done
fi
export LC_ALL=C

in_git=0
if [ "${SCAN_NO_GIT:-0}" != "1" ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then in_git=1; fi

list_files() {       # NUL-separated: git quotes a name with a quote or a backslash otherwise
  local path
  if [ $# -gt 0 ]; then
    for path in "$@"; do
      if [ -f "$path" ]; then printf '%s\0' "$path"; else list_folder "$path"; fi
    done
  else list_folder .
  fi
}

list_folder() {
  case "$1" in -*) set -- "./$1" ;; esac
  if [ "$in_git" = 1 ]; then
    git --literal-pathspecs ls-files -z --cached --others --exclude-standard -- "$1"
  else
    find "$1" \( -name node_modules -o -name .git -o -name dist -o -name build -o -name vendor \
      -o -name .venv -o -name __pycache__ -o -path '*/.claude/worktrees' \) -prune -o -type f -print0
  fi
}

# This skill's own scripts contain the patterns they look for.
skip='(^|/)deterministic-checks/scripts/'
[ -z "${SCAN_EXCLUDE:-}" ] || skip="$skip|$SCAN_EXCLUDE"
images='\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tgz|jar|exe|dll|so|dylib|woff2?|ttf|eot|mp4|mov|mp3|wasm|sqlite|db)$'
# Files that hold a private key or local secrets by definition.
private='(^|/)(id_(rsa|dsa|ecdsa|ed25519)|\.env(\.[a-z]+)?\.local|\.netrc|\.git-credentials|\.pgpass|[^/]+\.(p12|pfx|ppk|jks|keystore))$'

# A file that was named in the call may be one that git ignores; then it is private already.
ignored_files=""
if [ "$in_git" = 1 ] && [ "$named_files" = 1 ]; then
  ignored_files="$(printf '%s\n' "$@" | git check-ignore --stdin 2>/dev/null)" || true
fi
export ignored_files

windows="$(pwd -W 2>/dev/null)" || windows=""      # C:/work, the name of this folder in Git Bash; other systems have no -W
files=(); packages=(); named=""; text=0; last=""
shopt -s nocasematch
while IFS= read -r -d '' path; do
  [ "$path" != "$last" ] || continue               # git lists an unmerged file once per version
  last="$path"
  [[ $path =~ $skip ]] && continue
  [ -f "$path" ] || continue                       # a pipe or a socket would never end
  # What a tracked link points to is scanned under its own name, or is not part of the repository.
  if [ "$in_git" = 1 ] && [ "$named_files" = 0 ] && [ -L "$path" ]; then continue; fi
  case "$path" in "$PWD"/*) path="${path#"$PWD"/}" ;; *) if [ -n "$windows" ]; then path="${path//\\//}"; path="${path#"$windows"/}"; fi ;; esac
  case "$path" in /*|[A-Za-z]:*) full="$path" ;; *) full="./${path#./}" ;; esac
  files+=("$full")
  case "$path" in package.json|*/package.json) packages+=("$full") ;; esac
  [[ $path =~ $images ]] || text=$((text + 1))
  if [ "$in_git" = 1 ] && [[ $path =~ $private ]] && [[ $path != *debug.keystore ]] && [[ $'\n'$ignored_files$'\n' != *$'\n'"$path"$'\n'* ]]; then
    named="$named
PRIVATE FILE NOT IGNORED BY GIT	${full//[$'\n\t']/?}	add it to .gitignore, remove it from the history, and replace the secret"
  fi
done < <(list_files "$@")
shopt -u nocasematch

if [ "${#files[@]}" -eq 0 ] && [ "$named_files" = 1 ] && [ "$format" = text ]; then
  echo "nothing to scan: every named file is excluded"
  exit 0
fi
if [ "${#files[@]}" -eq 0 ]; then
  echo "error: no files to scan under $(pwd)" >&2
  exit 2
fi

stop() { echo "error: could not scan ($1); nothing here is known to be clean" >&2; exit 2; }

# A package with a "bin" entry is a command-line tool, where console.log is the output.
cli_folders=""
if [ "${#packages[@]}" -gt 0 ]; then
  cli_folders="$(printf '%s\0' "${packages[@]}" | xargs -0 awk '/^[ \t]*"bin"[ \t]*:/ { f = FILENAME; sub(/package\.json$/, "", f); print f }')" || stop "awk failed"
fi
export cli_folders

# NUL-separated so names with spaces are scanned, and batched so there is no process per file.
findings="$(printf '%s\0' "${files[@]}" | xargs -0 awk -v in_git="$in_git" -f "$here/secrets.awk" -f "$here/scan.awk")" || stop "awk failed"
large="$(printf '%s\0' "${files[@]}" | xargs -0 sh -c 'find "$@" -maxdepth 0 -size +5242880c' _ |
  awk '!/(\.lock|-lock\.(json|yaml)|\.min\.js|\/bun\.lockb|\/go\.sum|\/npm-shrinkwrap\.json)$/ { print "LARGE FILE (over 5 MB)\t" $0 "\t" }')" || stop "find failed"

# UTF-16 text has a NUL in every ASCII character. It is rare, so each file gets its own pass.
utf16="$(printf '%s\n' "$findings" | awk -F '\t' '$1 == "UTF16" { print $2 }')"
findings="$(printf '%s\n' "$findings" "$named" "$large" | awk -F '\t' 'NF && $1 != "UTF16"')"
while IFS= read -r path; do
  [ -n "$path" ] || continue
  more="$(tr -d '\000\376\377' < "$path" | awk -v shown="$path" -v in_git="$in_git" -f "$here/secrets.awk" -f "$here/scan.awk")" || stop "$path"
  findings="$findings${more:+
$more}"
done <<< "$utf16"

# A folder without any text was hardly what somebody meant. Files that were named are what they are.
[ -n "$findings" ] || [ "$text" -gt 0 ] || [ "$named_files" = 1 ] || stop "only binary files here"
printf '%s\n' "$findings" | awk NF | sort | awk -v format="$format" -v text="$text" -v binary="$((${#files[@]} - text))" -f "$here/report.awk" && exit 0
status=$?
[ "$status" -eq 1 ] || stop "the report failed"
exit 1
