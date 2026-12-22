#!/usr/bin/env bash
# Opt-in evidence gate. Registered on PostToolUse, PostToolUseFailure, and Stop.
# It records which source files were edited and whether a real check (tests, build, lint,
# type check) passed afterwards. If Claude tries to finish with edits that no passing check
# covers, it is sent back once to run the check or to say plainly what is not verified.
#
# Enable with the plugin option `proof_gate`, or PROOF_GATE=1 when wiring it by hand.
# PROOF_GATE_CHECKS adds a regular expression for project-specific check commands.
case "${CLAUDE_PLUGIN_OPTION_PROOF_GATE:-${PROOF_GATE:-0}}" in 1|true|TRUE|yes|on) ;; *) exit 0 ;; esac

case "${BASH_SOURCE[0]}" in */*) lib="${BASH_SOURCE[0]%/*}/lib" ;; *) lib=lib ;; esac
state="${CLAUDE_PLUGIN_DATA:-${TMPDIR:-/tmp}/claude-proof-gate-${UID:-0}}/proof-gate"
[ -d "$state" ] || mkdir -p "$state" || exit 0
export PROOF_GATE_CHECKS="${CLAUDE_PLUGIN_OPTION_PROOF_GATE_CHECKS:-${PROOF_GATE_CHECKS:-}}"
# An invalid pattern would make awk stop; bash reports one with status 2.
[[ x =~ $PROOF_GATE_CHECKS ]]
if [ $? -eq 2 ]; then
  echo "proof gate: the extra check pattern is not a valid regular expression and was ignored" >&2
  PROOF_GATE_CHECKS=""
fi
LC_ALL=C PROOF_GATE_STATE="$state" exec awk -f "$lib/json-fields.awk" -f "$lib/shell-text.awk" -f "$lib/proof-gate.awk"
