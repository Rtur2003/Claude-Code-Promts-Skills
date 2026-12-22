# Parses a Claude Code hook payload with POSIX awk only, so the hooks work on machines
# without jq, Python, or Node, and cost one process per call.
#
# parse_payload(buf) fills:
#   field["name"]             top-level string/number/boolean fields
#   field["tool_input.name"]  that key at any depth inside tool_input
#                             (repeated keys are joined with newlines)
#
# Splitting on the quote character keeps this linear on large Write payloads.

function trailing_backslashes(s,    n, i) {
  n = 0
  for (i = length(s); i > 0 && substr(s, i, 1) == "\\"; i--) n++
  return n
}

function decode(s) {
  if (index(s, "\\") == 0) return s
  gsub(/\\\\/, "\001", s)
  gsub(/\\n/, "\n", s)
  gsub(/\\t/, "\t", s)
  gsub(/\\r/, "", s)
  gsub(/\\\//, "/", s)
  gsub(/\\"/, "\"", s)
  gsub(/\\u0026/, "\\&", s)
  gsub(/\\u003[cC]/, "<", s)
  gsub(/\\u003[eE]/, ">", s)
  gsub(/\\u0027/, "'", s)
  gsub(/\\u2019/, "'", s)
  gsub(/\\u0022/, "\"", s)
  gsub(/\001/, "\\", s)
  return s
}

function emit(value,    name) {
  if (depth == 1) name = key[1]
  else if (key[1] == "tool_input") name = "tool_input." key[depth]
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

function parse_payload(buf,    part, count, i, str, after) {
  depth = 0
  count = split(buf, part, "\"")
  structure(part[1])
  i = 2
  while (i <= count) {
    str = part[i]
    while (trailing_backslashes(part[i]) % 2 == 1 && i < count) {
      i++
      str = str "\"" part[i]
    }
    i++
    after = (i <= count) ? part[i] : ""
    if (after ~ /^[ \t\r\n]*:/) key[depth] = str
    else emit(str)
    structure(after)
    i++
  }
}

# `reason` must not contain quotes, backslashes, or control characters.
function decide(decision, reason) {
  printf "{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"permissionDecision\":\"%s\",\"permissionDecisionReason\":\"%s\"}}\n", decision, reason
}
