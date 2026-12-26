#!/usr/bin/env bash
# Entry of the hooks in .pre-commit-hooks.yaml: run.sh diff-integrity|scan|dependency-check [arguments]
#
# pre-commit puts unstaged changes aside before it starts a hook, so the working tree is what will be
# committed, plus files that git does not know yet. Those are left out here.
set -euo pipefail

skills="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../skills" && pwd)"
check="${1:-}"; [ $# -eq 0 ] || shift

if [ "$check" = scan ]; then
  exec bash "$skills/deterministic-checks/scripts/scan.sh" "$@"
fi

python=""
for name in python3 python; do
  found="$(command -v "$name")" || continue
  # Windows puts a placeholder there that only names the Microsoft Store.
  case "$found" in */WindowsApps/*) "$found" -c "" >/dev/null 2>&1 || continue ;; esac
  python="$found"; break
done
[ -n "$python" ] || { echo "error: Python 3.10 or newer is needed" >&2; exit 2; }
if ! git rev-parse --verify --quiet HEAD >/dev/null; then
  echo "$check: this is the first commit, so there is no earlier version to compare with"
  exit 0
fi

case "$check" in
  diff-integrity)
    # An ignore rule for everything hides the files that are not part of this commit.
    ignore="$(mktemp)"
    trap 'rm -f "$ignore"' EXIT
    printf '*\n' > "$ignore"
    export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.excludesFile GIT_CONFIG_VALUE_0="$ignore"
    "$python" "$skills/diff-integrity/scripts/check_diff.py" --base HEAD "$@" ;;
  dependency-check)
    "$python" "$skills/dependency-check/scripts/check_deps.py" --base HEAD "$@" ;;
  *) echo "error: unknown check '$check' (diff-integrity, scan, or dependency-check)" >&2; exit 2 ;;
esac
