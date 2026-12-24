#!/usr/bin/env bash
# Stop hook. Runs the diff-integrity check on the change when Claude wants to finish, and speaks
# only when the change holds a HIGH finding, such as a skipped test or a check that can no longer fail.
#
# Plugin option `integrity_gate`, or INTEGRITY_GATE when wired by hand:
#   off      does nothing
#   observe  shows the finding to you, once, and lets Claude finish (the default)
#   on       sends Claude back once per finding, to repair it or to give the reason
# Needs git and Python 3.10 or newer. Without them, outside a repository, and when the check
# could not run, it stays silent and lets Claude finish.
mode="${CLAUDE_PLUGIN_OPTION_INTEGRITY_GATE:-${INTEGRITY_GATE:-observe}}"
case "$mode" in observe|on) ;; *) exit 0 ;; esac

IFS= read -r -d '' payload
[[ $payload =~ \"stop_hook_active\"[[:space:]]*:[[:space:]]*true ]] && exit 0

# No process is started outside a git repository.
[[ $payload =~ \"cwd\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]] && folder="${BASH_REMATCH[1]//\\\\//}" || folder="$PWD"
until [ -e "$folder/.git" ]; do
  case "$folder" in */*) folder="${folder%/*}" ;; *) exit 0 ;; esac
done

python=""
for name in python3 python; do
  found="$(command -v "$name")" || continue
  # Windows puts a placeholder there that only names the Microsoft Store.
  case "$found" in */WindowsApps/*) "$found" -c "" >/dev/null 2>&1 || continue ;; esac
  python="$found"; break
done
[ -n "$python" ] || exit 0
# On a Mac without the developer tools this file is a stub that opens an installer window.
if [ "$python" = /usr/bin/python3 ] && [ "${OSTYPE#darwin}" != "$OSTYPE" ]; then xcode-select -p >/dev/null 2>&1 || exit 0; fi

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
printf '%s' "$payload" | "$python" "$lib/integrity_gate.py" "$mode" 2>/dev/null
exit 0
