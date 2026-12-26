# Parses a Claude Code hook payload with POSIX awk only, so the hooks work on machines
# without jq, Python, or Node, and cost one process per call.
#
# parse_payload(buf) fills:
#   field["name"]             top-level string/number/boolean fields
#   field["tool_input.name"]  that key at any depth inside tool_input
#                             (repeated keys are joined with newlines)
#   field["tool_response.name"]  the first 200 characters, still escaped
#
# Linear in the size of the payload: escaped backslashes and quotes are swapped for control
# characters first (JSON never holds a raw one), so every remaining quote ends a string and
# one split() finds them all. RS makes the payload arrive as one record. Long text is halved
# before gsub, because in some awks (busybox) one gsub is quadratic in the number of matches.

BEGIN { RS = "\001" }

# Where to cut a long string: near the middle, and never inside an escape sequence.
function middle(s,    at, i, run) {
  at = int(length(s) / 2)
  for (i = 0; i < 200; i++) if (index(substr(s, at - i - 5, 6), "\\") == 0) return at - i
  for (run = 0; run < at - 1 && substr(s, at - run, 1) == "\\"; run++) ;
  return at - run % 2
}

# Hides escaped backslashes and quotes, so that a quote always ends a string.
function hide_escapes(s,    at) {
  if (index(s, "\\") == 0) return s
  if (length(s) > 8000) {
    at = middle(s)
    return hide_escapes(substr(s, 1, at)) hide_escapes(substr(s, at + 1))
  }
  gsub(/\\\\/, "\001", s)
  gsub(/\\"/, "\002", s)
  return s
}

function decode(s,    at) {
  if (s !~ /[\\\001\002]/) return s
  if (length(s) > 8000) {
    at = middle(s)
    return decode(substr(s, 1, at)) decode(substr(s, at + 1))
  }
  gsub(/\\n/, "\n", s)
  gsub(/\\t/, "\t", s)
  gsub(/\\r/, "", s)
  gsub(/\\\//, "/", s)
  gsub(/\\u0026/, "\\&", s)
  gsub(/\\u003[cC]/, "<", s)
  gsub(/\\u003[eE]/, ">", s)
  gsub(/\\u0027/, "'", s)
  gsub(/\\u2019/, "'", s)
  gsub(/\\u0022/, "\"", s)
  gsub(/\002/, "\"", s)
  gsub(/\001/, "\\", s)
  return s
}

function emit(value,    name) {
  if (depth == 1) name = key[1]
  else if (key[1] == "tool_input") name = "tool_input." key[depth]
  else if (key[1] == "tool_response") { field["tool_response." key[depth]] = substr(value, 1, 200); return }
  else return
  value = decode(value)
  # Not a one-line `? :`: awks differ on whether the assignment creates the key first.
  if (name in field) value = field[name] "\n" value
  field[name] = value
}

# Structural text between two strings: braces, commas, colons, bare scalars.
function structure(s,    i, c, scalar) {
  scalar = ""
  for (i = 1; i <= length(s); i++) {
    c = substr(s, i, 1)
    if (c ~ /[a-zA-Z0-9.+-]/) { scalar = scalar c; continue }
    if (scalar != "") { emit(scalar); scalar = "" }
    if (c == "{") { depth++; key[depth] = "" }
    else if (c == "[") { depth++; key[depth] = key[depth - 1] }
    else if (c == "}" || c == "]") depth--
  }
  if (scalar != "") emit(scalar)
}

function parse_payload(buf,    part, count, i) {
  depth = 0
  count = split(hide_escapes(buf), part, "\"")
  structure(part[1])
  for (i = 2; i <= count; i += 2) {
    if (part[i + 1] ~ /^[ \t\r\n]*:/) key[depth] = part[i]
    else emit(part[i])
    structure(part[i + 1])
  }
}

# `reason` must not contain quotes, backslashes, or control characters.
function decide(decision, reason) {
  printf "{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"%s\",\"permissionDecisionReason\":\"%s\"}}\n", decision, reason
}
