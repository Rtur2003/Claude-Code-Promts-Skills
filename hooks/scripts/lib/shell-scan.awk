# Reads a shell command the way a shell does, and hands over each simple command.
#
# scan(text, is_ps, level) tokenizes quotes, separators, $(...), heredocs, and redirects.
# So `git push origin main --force` is one command with four words, and the text of
# `git commit -m "document rm -rf /"` is one word that nobody executes.
#
# Needs shell-text.awk. The file that uses this one defines:
#   run_command(w, i, n, is_ps, level)   one simple command, words w[i..n], quotes removed
#   run_heredoc(kind, body, level)       a heredoc body, when run_command set wants[level]
#   on_redirect(word)                    a file that output goes to
#
# is_ps=1 switches to PowerShell quoting (backslash is literal, backtick escapes, @'...'@).
#
# Per nesting level:
#   count      words read so far           redirect  the next word is a redirect target
#   here       the <<< text                out_file  the last file written with > or >>, in_file: read with <
#   wants      what to do with a heredoc   pending   a heredoc body follows
#   before     the command piped into this one, words joined with newlines
#   array_name NAME while reading the words of NAME=(...)
#   got        "curl" once a command at this level fetched something from the network
# `next_op` is the separator after the current command: | || & && ; ( ) newline, or "".
#
# A value nobody can know from the text becomes a marker word: $() or <(), and $(curl) or
# <(curl) when a download inside it produces that value.

function add_word(w, word, level) {
  if (redirect[level] ~ />$/) {
    on_redirect(word)
    if (redirect[level] == ">" && word !~ /^([0-9-]|\/dev\/.*)$/) out_file[level] = word
  }
  else if (redirect[level] == "<<<") here[level] = word
  else if (redirect[level] == "<") in_file[level] = word
  else if (redirect[level] == "") w[++count[level]] = word
  redirect[level] = ""
}

function join_from(w, i, n, sep,    out) {
  out = (i <= n) ? w[i] : ""
  for (i++; i <= n; i++) out = out sep w[i]
  return out
}

function end_command(w, op, is_ps, level) {
  redirect[level] = ""
  if (count[level] == 0) { out_file[level] = ""; return }
  next_op = op
  # A closing parenthesis that nothing opened ends a `case` pattern, not a command.
  if (op != ")" || shells || is_ps) run_command(w, 1, count[level], is_ps, level)
  before[level] = (op == "|") ? join_from(w, 1, count[level], "\n") : ""
  here[level] = ""; out_file[level] = ""; in_file[level] = ""
  count[level] = 0
  split("", w)
}

# What stands for the output of a command inside another command.
function marker(inner, open, level) {
  if (inner ~ /^[ \t]*(pwd|git rev-parse --show-toplevel)[ \t]*$/) return "$PWD"
  if (inner ~ /^[ \t]*mktemp( |$)/) return "/tmp/mktemp"
  return open "(" got[level + 1] ")"
}

function scan(s, is_ps, level,    i, c, d, q, cur, started, w, end, esc, marks, m, mark, tabs, inner, old_cwd, old_sure, piece) {
  got[level] = ""
  if (level > 6) return
  old_cwd = cwd; old_sure = cwd_sure
  count[level] = 0; array_name[level] = ""; redirect[level] = ""; here[level] = ""; before[level] = ""; wants[level] = ""; pending[level] = 0
  out_file[level] = ""; in_file[level] = ""; source[level] = ""; filtered[level] = 0
  cur = ""; started = 0; q = ""; marks = 0
  esc = is_ps ? "`" : "\\"
  for (i = 1; i <= length(s); i++) {
    # Ordinary text in one step instead of one character at a time.
    # The last pattern is a string because busybox reads "\/" in a bracket as two characters.
    piece = substr(s, i, 200)
    if (q == "'" ? match(piece, /^[^']+/) : q == "\"" ? match(piece, /^[^"\\$`]+/) : match(piece, "^[A-Za-z0-9_./,:=+%~-]+")) {
      cur = cur substr(piece, 1, RLENGTH); started = 1
      i += RLENGTH - 1
      continue
    }
    c = substr(piece, 1, 1)
    if (q == "'") { q = ""; continue }
    if (c == esc && i < length(s)) {
      i++
      d = substr(s, i, 1)
      if (d != "\n") {
        # Inside double quotes a backslash is only special before these characters.
        if (q == "\"" && !is_ps && d !~ /["\\$`]/) cur = cur c
        cur = cur d; started = 1
      }
      continue
    }
    if (c == "$" && substr(s, i + 1, 1) == "(") {
      end = close_paren(s, i + 2, is_ps)
      inner = substr(s, i + 2, end - i - 2)
      scan(inner, is_ps, level + 1)
      cur = cur marker(inner, "$", level)
      started = 1; i = end
      continue
    }
    if (c == "`" && !is_ps) {
      end = index(substr(s, i + 1), "`")
      if (end > 0) {
        inner = substr(s, i + 1, end - 1)
        scan(inner, is_ps, level + 1)
        cur = cur marker(inner, "$", level); started = 1; i += end
        continue
      }
    }
    if (q == "\"") {
      if (c == "\"") q = ""; else cur = cur c
      continue
    }
    if (is_ps && c == "@" && (end = here_string_end(s, i))) {
      cur = cur substr(s, i + 3, end - i - 5); started = 1; i = end
      continue
    }
    if (!is_ps && c == "$" && substr(s, i + 1, 1) == "'") {
      end = ansi_end(s, i + 2)
      cur = cur substr(s, i + 2, end - i - 2); started = 1; i = end
      continue
    }
    if (c == "$" && substr(s, i + 1, 1) == "{" && (end = index(substr(s, i), "}")) && (is_ps || substr(s, i, end) !~ /\$\(|["'`]/)) {
      cur = cur substr(s, i, end); started = 1; i += end - 1
      continue
    }
    if (c == "'" || c == "\"") { q = c; started = 1; continue }

    if (c == "#" && !started) {
      end = index(substr(s, i), "\n")
      if (end == 0) break
      i += end - 2
      continue
    }
    if (!is_ps && (c == "<" || c == ">") && substr(s, i + 1, 1) == "(") {      # <(...) and >(...)
      end = close_paren(s, i + 2, 0)
      inner = substr(s, i + 2, end - i - 2)
      scan(inner, 0, level + 1)
      cur = cur marker(inner, c, level); started = 1; i = end
      continue
    }
    if (c == "<" || c == ">" || (c == "&" && substr(s, i + 1, 1) == ">")) {
      if (is_ps && substr(s, i, 2) == "<#" && (end = index(substr(s, i), "#>"))) { i += end; continue }
      if (started && cur !~ /^[0-9*]$/) add_word(w, cur, level)
      d = (cur == "2") ? "2>" : ">"
      cur = ""; started = 0
      if (substr(s, i, 3) == "<<<") { i += 2; redirect[level] = "<<<"; continue }
      if (substr(s, i, 2) == "<<" && !is_ps) {
        i = read_mark(s, i)
        mark[++marks] = here_mark; tabs[marks] = here_tabs; pending[level] = 1
        continue
      }
      redirect[level] = (c == "<") ? "<" : d
      while (substr(s, i + 1, 1) ~ /^[>&|]$/) i++
      continue
    }

    if (c ~ /[ \t\r]/) {
      if (started) { add_word(w, cur, level); cur = ""; started = 0 }
      continue
    }
    if (c ~ /[;|&()\n]/ || (is_ps && (c == "}" || (c == "{" && !started)))) {
      if (started) { add_word(w, cur, level); cur = ""; started = 0 }
      if (c ~ /[|&]/ && substr(s, i + 1, 1) == c) { d = c c; i++ } else d = c
      end_command(w, d, is_ps, level)
      if (c == ")") array_name[level] = ""
      if (!is_ps && c == "(") { shell_cwd[++shells] = cwd; shell_sure[shells] = cwd_sure }
      if (!is_ps && c == ")" && shells) { cwd = shell_cwd[shells]; cwd_sure = shell_sure[shells--] }
      if (c == "\n" && marks) {
        for (m = 1; m <= marks; m++) {
          end = skip_body(s, i, mark[m], tabs[m])
          if (!end) continue
          i = end
          if (wants[level] != "") run_heredoc(wants[level], here_body, level)
        }
        marks = 0; pending[level] = 0; wants[level] = ""
      }
      continue
    }
    cur = cur c; started = 1
  }
  if (started) add_word(w, cur, level)
  end_command(w, "", is_ps, level)
  if (level) { cwd = old_cwd; cwd_sure = old_sure }
}

# {a,b} becomes a newline-separated list. A pattern with no comma stays as it is.
function braces(word, depth,    at, i, c, level, from, n, part, out, tail) {
  if (depth > 5 || word !~ /[{].*,.*[}]/) return word
  for (at = 1; at <= length(word); at++) {
    if (substr(word, at, 1) != "{" || substr(word, at - 1, 1) == "$") continue
    level = 0; n = 0; from = at + 1
    for (i = at; i <= length(word); i++) {
      c = substr(word, i, 1)
      if (c == "{") level++
      else if (c == "}") level--
      if ((c == "," && level == 1) || level == 0) { part[++n] = substr(word, from, i - from); from = i + 1 }
      if (level == 0) break
    }
    if (n < 2 || level) continue
    tail = substr(word, i + 1); out = ""
    for (i = 1; i <= n && length(out) < 4000; i++) out = out (i > 1 ? "\n" : "") braces(substr(word, 1, at - 1) part[i] tail, depth + 1)
    return out
  }
  return word
}
