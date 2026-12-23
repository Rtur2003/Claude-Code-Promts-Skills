#!/usr/bin/env bash
# Entry point for action.yml. Writes both reports to the log and the job summary.
# Exit code: 0 = clean, 1 = a blocking finding, 2 = a check could not run.
set -uo pipefail

skills="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
base="${BASE:-}"
[ -n "$base" ] || [ -z "${BASE_REF:-}" ] || base="origin/$BASE_REF"
if [ -z "$base" ]; then
  echo "error: no base to compare with. Run on pull_request events, or set the 'base' input." >&2
  exit 2
fi
if ! git merge-base "$base" HEAD >/dev/null 2>&1; then
  echo "error: no common history with '$base'. Use actions/checkout with fetch-depth: 0." >&2
  exit 2
fi
# On Windows, `python3` can be a Microsoft Store placeholder, so try to run it.
python=""
for candidate in python3 python; do
  if "$candidate" -c "" >/dev/null 2>&1; then python="$candidate"; break; fi
done
[ -n "$python" ] || { echo "error: Python is not installed" >&2; exit 2; }

worst=0
report() {
  local title="$1" output code; shift
  output="$("$@" 2>&1)"; code=$?
  printf '%s\n%s\n\n' "== $title" "$output"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    printf '### %s\n\n```text\n%s\n```\n\n' "$title" "$output" >> "$GITHUB_STEP_SUMMARY"
  fi
  # A finding (1) outranks an incomplete check (2).
  if [ "$code" -eq 1 ] || [ "$worst" -eq 0 ]; then worst=$code; fi
}

set -- --base "$base"
[ "${STRICT:-false}" != "true" ] || set -- "$@" --strict
[ -z "${EXCLUDE:-}" ] || set -- "$@" --exclude "$EXCLUDE"
report "Diff integrity" "$python" "$skills/diff-integrity/scripts/check_diff.py" "$@"
if [ "${DEPENDENCIES:-true}" = "true" ]; then
  report "New dependencies" "$python" "$skills/dependency-check/scripts/check_deps.py" --base "$base"
fi
exit "$worst"
