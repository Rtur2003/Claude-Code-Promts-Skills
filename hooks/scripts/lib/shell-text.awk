# Finds where quotes, heredocs, and $(...) end, so that text inside them is not mistaken for
# commands. Used by irreversible.awk and proof-gate.awk. Every function takes the whole
# command and an index, and returns an index. No quotes are removed here.

# Index of the last character of the PowerShell here-string that starts at `i`, or 0.
function here_string_end(s, i,    mark, at) {
  if (substr(s, i, 3) !~ /^@['"]\n$/) return 0
  mark = substr(s, i + 1, 1)
  at = index(substr(s, i + 2), "\n" mark "@")
  return at ? i + at + 3 : 0
}

# Index of the quote closing $'...' whose first character is at `i`.
function ansi_end(s, i) {
  for (; i <= length(s); i++) {
    if (substr(s, i, 1) == "\\") i++
    else if (substr(s, i, 1) == "'") return i
  }
  return length(s)
}

# Reads the delimiter of the `<<` at `i` into here_mark and here_tabs. Returns its last index.
function read_mark(s, i,    c, rest, len) {
  i += 2; here_tabs = 0
  if (substr(s, i, 1) == "-") { here_tabs = 1; i++ }
  while (substr(s, i, 1) ~ /^[ \t]$/) i++
  c = substr(s, i, 1)
  if (c == "'" || c == "\"") {
    len = index(substr(s, i + 1), c)
    here_mark = len ? substr(s, i + 1, len - 1) : ""
    return i + len
  }
  rest = substr(s, i, 80)
  len = match(rest, /^[^ \t\n;|&<>()]+/) ? RLENGTH : 0
  here_mark = substr(rest, 1, len)
  gsub(/\\/, "", here_mark)
  return i + len - 1
}

# `i` is the newline before a heredoc body. Sets here_body, and returns the last index of
# the closing line. Returns 0 without a closing line: then it was no heredoc (1 << n).
function skip_body(s, i, mark, tabs,    rest, at, len) {
  if (mark == "") return 0
  rest = substr(s, i) "\n"
  if (tabs && mark ~ /^[A-Za-z0-9_]+$/) { at = match(rest, "\n\t*" mark "\n"); len = RLENGTH - 2 }
  else { at = index(rest, "\n" mark "\n"); len = length(mark) }
  if (!at) return 0
  here_body = substr(rest, 2, at - 2)
  return i + at - 1 + len
}

# Index of the parenthesis closing the one opened just before `i`.
function close_paren(s, i, is_ps,    level, c, q, end, marks, m, mark, tabs, esc) {
  level = 1; q = ""; marks = 0; esc = is_ps ? "`" : "\\"
  for (; i <= length(s); i++) {
    c = substr(s, i, 1)
    if (q == "'") { if (c == "'") q = ""; continue }
    if (c == esc) { i++; continue }
    if (c == "$" && substr(s, i + 1, 1) == "(") { i = close_paren(s, i + 2, is_ps); continue }
    if (q == "\"") { if (c == "\"") q = ""; continue }
    if (is_ps && c == "@" && (end = here_string_end(s, i))) { i = end; continue }
    if (!is_ps && c == "$" && substr(s, i + 1, 1) == "'") { i = ansi_end(s, i + 2); continue }
    if (c == "'" || c == "\"") q = c
    else if (c == "#" && substr(s, i - 1, 1) ~ /^[ \t\n;(]$/) {
      end = index(substr(s, i), "\n")
      if (!end) return length(s) + 1
      i += end - 2
    }
    else if (substr(s, i, 3) == "<<<") i += 2
    else if (!is_ps && substr(s, i, 2) == "<<") {
      i = read_mark(s, i)
      mark[++marks] = here_mark; tabs[marks] = here_tabs
    }
    else if (c == "\n" && marks) {
      for (m = 1; m <= marks; m++) if ((end = skip_body(s, i, mark[m], tabs[m]))) i = end
      marks = 0
    }
    else if (c == "(") level++
    else if (c == ")") { level--; if (level == 0) return i }
  }
  return length(s) + 1
}
