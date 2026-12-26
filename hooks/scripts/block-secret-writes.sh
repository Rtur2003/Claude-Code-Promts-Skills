#!/usr/bin/env bash
# PreToolUse hook (matcher: Write|Edit|NotebookEdit|Bash|PowerShell).
# Denies new content that contains a live-looking credential. Only the text being written is
# inspected, so an edit that removes a leaked key is allowed. For a shell command that is the
# text that echo, printf, cat <<EOF, tee, sed -i, or Set-Content puts into a file.
# A private file such as .env may hold a key when git ignores it. Needs only bash and awk,
# and runs git once, after a finding in such a file.

# bash reads a pipe byte by byte, which takes many seconds for a large file on Windows, so `cat` reads a long rest.
if IFS= read -r -d '' -n 8192 payload; then payload+="$(cat)" || exit 2; fi
shell_tool='"tool_name"[[:space:]]*:[[:space:]]*"(Bash|PowerShell)"'
writes='>|\\u003[Ee]|tee|sed|[Ss]et-[Cc]ontent|[Aa]dd-[Cc]ontent|[Oo]ut-[Ff]ile'
long_text='[A-Za-z0-9_+/=.-]{16}|PRIVATE KEY|[Mm][Nn][Ee][Mm][Oo]|[Pp][Hh][Rr][Aa][Ss][Ee]|://'
if [[ $payload =~ $shell_tool ]]; then
  # A command that writes no file, or holds no long run of characters, cannot store a key.
  [[ $payload =~ $writes ]] || exit 0
  [[ ${payload#*\"command\"} =~ $long_text ]] || exit 0
fi

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
out="$(printf '%s' "$payload" | LC_ALL=C awk -f "$lib/json-fields.awk" -f "$lib/secrets.awk" -f "$lib/shell-text.awk" -f "$lib/shell-scan.awk" -f "$lib/secrets-main.awk")" || {
  echo "The credential guard could not run (awk failed), so the write was blocked." >&2
  exit 2
}
case "$out" in
  '') exit 0 ;;
  '@private '*)
    path="${out%%$'\n'*}"; path="${path#@private }"
    case "$path" in '~/'*) path="$HOME/${path#'~/'}" ;; esac
    folder="${path%/*}"
    while [ -n "$folder" ] && [ ! -d "$folder" ] && [ "$folder" != "${folder%/*}" ]; do folder="${folder%/*}"; done
    git -C "${folder:-/}" check-ignore -q -- "$path" 2>/dev/null
    case $? in
      0) exit 0 ;;                                    # ignored: this is where the key belongs
      1) printf '%s\n' "${out#*$'\n'}" ;;
      *) printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"This puts what looks like a live credential into a private file outside any git repository. Confirm that the file is not shared, backed up, or synced."}}' ;;
    esac ;;
  *) printf '%s\n' "$out" ;;
esac
