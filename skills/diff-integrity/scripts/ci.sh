#!/usr/bin/env bash
# Entry point for action.yml: finds Python, then ci.py runs the checks and writes the reports.
# Exit code: 0 = clean, 1 = a blocking finding, 2 = a check could not run.
set -uo pipefail

# On Windows, `python3` can be a Microsoft Store placeholder, so try to run it.
for candidate in python3 python; do
  if "$candidate" -c "" >/dev/null 2>&1; then
    exec "$candidate" "$(dirname "${BASH_SOURCE[0]}")/ci.py"
  fi
done
echo "error: Python is not installed" >&2
exit 2
