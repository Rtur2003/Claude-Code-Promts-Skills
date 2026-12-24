# Classifies a shell command by what it would execute, not by substring.
# classify(command, is_ps) sets `verdict` to "deny", "ask", or "" and `reason` to why.
# deny = a disk, a home, or a system would be gone. ask = hard or impossible to undo.
#
# Needs shell-text.awk, shell-scan.awk, and irreversible-rules.awk (the table of vendor
# commands). A reason goes into JSON as it is: no quotes, backslashes, or control characters.
#
# What it knows beyond the words of one command:
#   var[name]    values assigned earlier in the same command, when they are literal
#   cwd          the folder after `cd`; cwd_sure is 0 when that `cd` may have failed
#   start_dir    where the command starts, project_dir the project, home_dir the home: from work_places()
#   source, filtered, got_pipe    where the data in a pipeline came from, per level

function classify(command, is_ps,    k) {
  verdict = ""; reason = ""
  for (k in var) delete var[k]
  for (k in saved) delete saved[k]
  cwd = ""; cwd_sure = 1; cwd_checked = 0; cd_state = ""; errexit = 0; shells = 0
  ps_downloads = 0; ps_invokes = 0; cloned = 0
  scan(command "\n", is_ps, 0)
  if (ps_downloads && ps_invokes) remote_code()
}

function flag(level, why) {
  if (verdict == "deny" || (verdict == "ask" && level == "ask")) return
  verdict = level
  reason = why
}

function remote_code() {
  flag("ask", "This runs code from the network that nobody has read. Download it to a file, read it, then run that file.")
}

function on_redirect(word) {
  if (word ~ /^\/dev\/(sd|hd|nvme|vd|disk|mmcblk)/)
    flag("deny", "Writing directly to a block device destroys the disk contents.")
}

function run_heredoc(kind, body, level) {
  if (kind == "sh") scan(body, 0, level + 1)
  else if (kind == "db") check_sql(body)
  else if (kind == "redis") check_flush(body)
  else if (kind == "code") check_code(body, level)
}

# One simple command: remembers assignments, checks the rest, and keeps track of `cd`.
function run_command(w, i, n, is_ps, level,    k, prog, from) {
  if (array_name[level] != "") {                              # DIRS=(/etc /usr), also over several lines
    array_words[level] = array_words[level] (array_words[level] == "" ? "" : "\n") join_from(w, i, n, "\n")
    if (array_name[level] ~ /\+$/) delete var[substr(array_name[level], 1, length(array_name[level]) - 1)]
    else set_var(array_name[level], array_words[level], is_ps)
    return
  }
  while (i < n && w[i] ~ /^(do|then|else|\{)$/) i++
  for (k = i; k <= n && w[k] ~ /^[A-Za-z_][A-Za-z0-9_]*\+?=/; k++) ;
  if (k > n) {
    if (next_op == "(" && w[n] ~ /=$/) { array_name[level] = substr(w[n], 1, length(w[n]) - 1); array_words[level] = ""; return }
    for (k = i; k <= n; k++) assign(w[k], is_ps)
    return
  }
  if (w[i] == "for" && w[i + 2] == "in") { set_var(w[i + 1], join_from(w, i + 3, n, "\n"), is_ps); return }
  if (is_ps && w[i] ~ /^\$[A-Za-z_][A-Za-z0-9_]*=?$/ && (w[i + 1] == "=" || w[i] ~ /=$/)) {
    k = w[i]; gsub(/[$=]/, "", k)
    if (n == i + 1 + (w[i + 1] == "=")) set_var(k, w[n], 1)
    else delete var[tolower(k)]
    i += 1 + (w[i + 1] == "=")
    if (i > n) return
  }
  else if (is_ps && w[i] ~ /^\$[A-Za-z_][A-Za-z0-9_]*=./) {
    k = index(w[i], "="); set_var(substr(w[i], 2, k - 2), substr(w[i], k + 1), 1)
    return
  }

  run_prog = ""; run_from = 0
  check(w, i, n, is_ps, level)
  prog = run_prog; from = run_from

  if (next_op == "|") {
    if (source[level] != "" && prog ~ /^(grep|egrep|rg|sed|awk|gawk|cut|head|tail|sort|uniq|tr|tee|cat|jq|gunzip|zcat|base64|perl|python[0-9.]*)$/) {
      if (prog !~ /^(sort|tee|cat|tr)$/) filtered[level] = 1
    }
    else { source[level] = prog (from <= n ? "\n" join_from(w, from, n, "\n") : ""); filtered[level] = 0 }
  }
  else { source[level] = ""; filtered[level] = 0 }

  # `cd x && ...` runs the rest only in x, and so does `cd x || exit`. After a plain `;` the
  # `cd` may have failed.
  if (prog == "cd") cd_state = (next_op == "||") ? "or" : ""
  else if (cd_state == "or" && prog ~ /^(exit|return)$/) { cwd_checked = 1; cd_state = "" }
  else cd_state = ""
  if (next_op ~ /^[;&\n]$/ && !errexit && !cwd_checked && cd_state == "") cwd_sure = 0
}

# ---------------------------------------------------------------- variables and folders

function assign(word, is_ps,    at, name) {
  at = index(word, "=")
  name = substr(word, 1, at - 1)
  if (name ~ /\+$/) { delete var[substr(name, 1, length(name) - 1)]; return }
  set_var(name, substr(word, at + 1), is_ps)
}

# Only literal text counts. $(...) and ${x:-y} are unknown, and unknown stays unexpanded.
function set_var(name, value, is_ps) {
  if (is_ps) name = tolower(name)
  value = expand(value, is_ps)
  if (length(value) > 4000 || value ~ /`|\$\{[^}]*[:#%\/]/ || (value ~ /\$\(/ && value != "$(curl)")) delete var[name]
  else var[name] = value
}

# All values a word can have, as a newline-separated list.
function expand(word, is_ps,    n, i, p, out) {
  if (!is_ps) word = braces(word, 0)
  if (word !~ /\$/) return word
  n = split(word, p, "\n")
  for (i = 1; i <= n && length(out) < 4000; i++) out = out (i > 1 ? "\n" : "") substitute(p[i], is_ps, 0)
  return out
}

function substitute(word, is_ps, depth,    pre, rest, token, name, n, i, v, out) {
  pre = ""; rest = word
  while (depth < 5 && match(rest, /\$([{][A-Za-z_][A-Za-z0-9_]*(\[[@*]\])?(:[?][^}]*|%\/)?[}]|[A-Za-z_][A-Za-z0-9_]*)/)) {
    token = substr(rest, RSTART, RLENGTH)
    pre = pre substr(rest, 1, RSTART - 1); rest = substr(rest, RSTART + RLENGTH)
    name = token; sub(/^\$[{]?/, "", name); sub(/[^A-Za-z0-9_].*$/, "", name)
    if (is_ps) name = tolower(name)
    if (name in var) {
      n = split(var[name], v, "\n")
      if (n == 0) return substitute(pre rest, is_ps, depth + 1)
      for (i = 1; i <= n && i <= 30 && length(out) < 4000; i++) out = out (i > 1 ? "\n" : "") each_line(pre, substitute(v[i] rest, is_ps, depth + 1))
      return out
    }
    pre = pre token
  }
  return word
}

function each_line(before_text, list,    n, i, p, out) {
  n = split(list, p, "\n")
  if (n < 2) return before_text list
  for (i = 1; i <= n; i++) out = out (i > 1 ? "\n" : "") before_text p[i]
  return out
}

# A relative path as seen from the start folder, when `cd` said where the command is.
function resolve(t) {
  if (cwd == "" || t ~ /^([\/~$%<]|[A-Za-z]:)/) return t
  t = cwd "/" t
  gsub(/\/(\.\/)+/, "/", t)
  while (match(t, /(^|\/)[^\/.~$][^\/]*\/\.\.(\/|$)/)) {
    if (RSTART == 1 && t !~ /^\//) { t = substr(t, RLENGTH + 1); if (t == "") t = "." }
    else t = substr(t, 1, RSTART) substr(t, RSTART + RLENGTH)
  }
  return t
}

# ---- the folder Claude works in. guard-main.awk passes the event's cwd, the project, and the home.

function work_places(start, project, home) {
  start_dir = path_key(start); project_dir = path_key(project); home_dir = path_key(home)
}

# One spelling for an absolute path, or "": /a/b/../c/ is /a/c, and C:\Work, /c/Work, /mnt/c/Work are c:/work.
function path_key(p,    n, i, part, out, kept) {
  gsub(/\\/, "/", p)
  sub(/^\/mnt\/[A-Za-z](\/|$)/, "&/", p); sub(/^\/mnt\//, "/", p)
  if (p ~ /^\/[A-Za-z](\/|$)/) p = substr(p, 2, 1) ":/" substr(p, 3)
  if (p ~ /^[A-Za-z]:(\/|$)/) p = tolower(p)
  else if (p !~ /^\//) return ""
  n = split(p, part, "/"); kept = 0
  for (i = 1; i <= n; i++) {
    if (part[i] == "" || part[i] == ".") continue
    if (part[i] == "..") { if (kept > (part[1] ~ /:$/)) kept--; continue }
    part[++kept] = part[i]
  }
  out = ""
  for (i = 1; i <= kept; i++) out = out (i == 1 && part[i] ~ /:$/ ? "" : "/") part[i]
  return out == "" ? "/" : out
}

# A target as an absolute path, or "" when a part of it is unknown.
function absolute(t,    here) {
  gsub(/\\/, "/", t)
  if (t ~ /^\$([{]CLAUDE_PROJECT_DIR[}]|CLAUDE_PROJECT_DIR(\/|$))/) t = known(project_dir) after_name(t)
  else if (t ~ /^(~|\$HOME|\$[{]HOME[}]|\$env:USERPROFILE)(\/|$)/) t = known(home_dir) after_name(t)
  else if (t ~ /^\$([{]PWD[}]|PWD(\/|$))/) {
    here = (cwd == "" || cwd ~ /\$/) ? start_dir : path_key(cwd ~ /^(\/|[A-Za-z]:)/ ? cwd : start_dir "/" cwd)
    t = known(here) after_name(t)
  }
  if (t ~ /[$%`<~]/) return ""
  if (t !~ /^(\/|[A-Za-z]:)/) { if (start_dir == "") return ""; t = start_dir "/" t }
  return path_key(t)
}

function known(folder) { return folder == "" ? "$" : folder }

function after_name(t) { sub(/^[^\/}]*[}]?/, "", t); return t }

# True if deleting `t` takes the project or the current folder with it. A current folder that is
# only a temporary or a generated one is no loss; the project counts wherever it is.
function holds_work(t,    a) {
  if (start_dir == "" && project_dir == "" || (a = absolute(t)) == "") return 0
  if (covers(a, project_dir)) return 1
  if (!covers(a, start_dir)) return 0
  if (project_dir == "") return 1
  return start_dir !~ /^\/(tmp|var\/tmp|var\/folders|private\/(tmp|var))\/|^[a-z]:\/users\/[^\/]*\/appdata\/local\/temp\// \
    && a !~ /\/(node_modules|dist|build|out|target|coverage|tmp|temp|\.next|\.turbo|\.cache|\.svelte-kit|\.nuxt|\.venv|venv|__pycache__)(\/[.]?[*])?$/
}

# True if `place` is the folder that `a` names, lies in it, or is what a trailing /* empties.
function covers(a, place,    n, m, i, x, y, re) {
  if (place == "" || place == "/") return 0
  n = split(a, x, "/"); m = split(place, y, "/")
  if (n == m + 1 && x[n] ~ /^([*]|[.][*]|[*][.][*])$/) n--
  if (n > m) return 0
  for (i = 1; i <= n; i++) {
    if (x[i] == y[i]) continue
    if (x[i] !~ /[*?]/ || x[i] ~ /[^A-Za-z0-9_.*? -]/ || (y[i] ~ /^[.]/ && x[i] !~ /^[.]/)) return 0
    re = x[i]; gsub(/[.]/, "[.]", re); gsub(/[*]/, ".*", re); gsub(/[?]/, ".", re)
    if (y[i] !~ ("^" re "$")) return 0
  }
  return 1
}

function change_folder(w, i, n, is_ps,    to) {
  i = skip_options(w, i, n, "")
  to = (i > n) ? "~" : expand(w[i], is_ps)
  gsub(/\\/, "/", to)
  if (to == "-" || to ~ /\n/) to = "$OLDPWD"
  if (to ~ /^\$\(/) to = "$UNKNOWN"
  cwd = resolve(to); cwd_sure = 1; cwd_checked = 0
}

# ---------------------------------------------------------------- helpers

function has(w, i, n, re) {
  for (; i <= n; i++) if (w[i] ~ re) return 1
  return 0
}

# Index of the first word that is not an option. `valued` matches options that take the next word.
function skip_options(w, i, n, valued) {
  while (i <= n && w[i] ~ /^-/) {
    if (w[i] == "--") return i + 1
    if (valued != "" && w[i] ~ ("^(" valued ")$")) i++
    i++
  }
  return i
}

# Index after `--`, or 0.
function after_dashes(w, i, n) {
  for (; i < n; i++) if (w[i] == "--") return i + 1
  return 0
}

# True if --name is given, also shortened the way git accepts it: `git clean --f`.
function long_option(w, i, n, name, min,    word) {
  for (; i <= n && w[i] != "--"; i++) {
    word = substr(w[i], 3)
    if (substr(w[i], 1, 2) == "--" && length(word) >= min && index(name, word) == 1) return 1
  }
  return 0
}

function base_name(word) {
  gsub(/\\/, "/", word); sub(/^.*\//, "", word)
  word = tolower(word)
  sub(/\.(exe|cmd|bat)$/, "", word)
  return word
}

# Keeps the reason safe to embed in JSON. The backslash goes first because some awks
# read "\/" inside a bracket expression as two characters and would let it through.
function printable(s) {
  gsub(/\\/, "/", s)
  gsub(/[^A-Za-z0-9 _.~$\/:{}*+@=-]/, "?", s)
  return substr(s, 1, 80)
}

function destructive_sql(s,    i, n, part) {
  s = tolower(s)
  gsub(/--[ \t][^\n]*/, " ", s)
  gsub(/'[^']*'/, "''", s)          # text inside a SQL string is data
  gsub(/[ \t\n]+/, " ", s)
  if (s ~ /(^|[^a-z_])drop (database|schema|table|column|owned|keyspace)/) return 1
  if (s ~ /(^|[^a-z_])truncate (table )?[a-z_"`.]/) return 1
  n = split(s, part, ";")
  for (i = 1; i <= n; i++) {
    if (part[i] ~ /(^|[^a-z_])where([^a-z_]|$)/) continue
    if (part[i] ~ /(^|[^a-z_])delete from [^ ]/) return 1
    if (part[i] ~ /(^|=) *update [^ ]+ set /) return 1
  }
  return 0
}

function check_sql(s) {
  if (destructive_sql(s))
    flag("ask", "This SQL drops, empties, or rewrites data (DROP, TRUNCATE, or DELETE/UPDATE without WHERE). Confirm the target database and that a backup exists.")
}

# "deny" for system roots, "home" for a home directory, "work" for the folder Claude works in,
# "ask" for broad or unset-variable targets, "system" below a system folder, "" otherwise.
function target_risk(t,    p, low, slashed) {
  p = t
  gsub(/\\/, "/", p); gsub(/\/+/, "/", p)
  if (p ~ /^\$\{?[A-Za-z_][A-Za-z0-9_]*\}?\/\*?$/ && p !~ /^\$\{?HOME/) return "ask"
  slashed = (p ~ /^\//)
  sub(/\/\.?\*$/, "", p); sub(/\/\.?$/, "", p)
  if (p == "") return (slashed || t ~ /^\//) ? "deny" : ""
  low = tolower(p)

  # One spelling for a Windows drive (/c, /mnt/c, C:) and for a home directory (~).
  sub(/^\/mnt\/[a-z]$/, "&/", low); sub(/^\/mnt\//, "/", low)
  if (low ~ /^\/[a-z](\/|$)/) low = substr(low, 2, 1) ":" substr(low, 3)
  sub(/\/$/, "", low)
  sub(/^(\$\{?home\}?|\$\{?env:(userprofile|home)\}?|%userprofile%|([a-z]:)?\/(users|home)\/[^\/]+)/, "~", low)
  sub(/^(\$\{?env:|%)localappdata[}%]?/, "~/appdata/local", low)
  sub(/^(\$\{?env:|%)appdata[}%]?/, "~/appdata/roaming", low)
  sub(/^(\$\{?env:|%)systemdrive[}%]?/, "c:", low)
  sub(/^(\$\{?env:|%)(systemroot|windir)[}%]?/, "c:/windows", low)
  sub(/^(\$\{?env:|%)programfiles[}%]?/, "c:/program files", low)

  if (low ~ /^~[a-z0-9_-]*$/) return "home"
  if (low ~ /^~\/(documents|desktop|downloads|pictures|music|videos|movies|library|onedrive|dropbox|projects|code|src|dev|work|workspace|repos|git|\.azure|\.docker|\.password-store|\.ssh|\.gnupg|\.aws|\.kube|\.config|\.local|\.local\/share|\.claude|appdata|appdata\/(local|roaming))$/) return "ask"
  if (p ~ /^\/(bin|boot|dev|etc|home|lib|lib64|mnt|opt|proc|root|sbin|srv|sys|usr|var|Users|System|Library|Applications|private|Volumes)$/) return "deny"
  if (p ~ /^\/(usr\/(bin|include|lib|lib64|libexec|local|local\/(bin|lib|share)|sbin|share)|var\/lib)$/) return "deny"
  if (p ~ /^\/var\/(db|log|mail|opt|spool|www)$/) return "ask"
  if (low ~ /^[a-z]:(\/(windows|users|program files( \(x86\))?|programdata))?$/) return "deny"
  if (low ~ /^[a-z]:\/windows\/(system32|syswow64|winsxs)(\/|$)/) return "deny"
  if (p == "$UNKNOWN") return "ask"
  if (p ~ /^\/usr\/local\/go(\/|$)|^\/usr\/local\/lib\/node_modules\/.|^\/usr\/share\/(doc|man|info|locale)(\/|$)|^\/var\/lib\/apt\/lists/) return ""   # documented clean-up steps
  if (p ~ /^\/(etc|usr|boot|bin|sbin|lib|lib64|System|Library|Applications|var\/lib)\/./) return "system"
  if (low ~ /^[a-z]:\/(windows\/temp|programdata\/(temp|chocolatey\/lib))(\/|$)/) return ""
  if (low ~ /^[a-z]:\/(windows|program files( \(x86\))?|programdata)\/./) return "system"
  if (p == "." || p == ".." || p == "*" || p == ".*" || p ~ /^(\.\.\/)*\.\.$/ || p ~ /^\$\{?PWD\}?$/) return "ask"
  if (p ~ /(^|\/)\.git$/) return cloned ? "" : "ask"         # a template that was cloned just now has no history of yours
  return holds_work(t) ? "work" : ""
}

# The highest risk among everything a word can stand for. Sets risk_word to the value it judged.
function word_risk(word, is_ps,    n, i, p, r, best, tries, t) {
  n = split(expand(word, is_ps), p, "\n")
  best = ""; risk_word = word
  for (i = 1; i <= n && i <= 60; i++) {
    # When the `cd` before it may have failed, the path counts from both folders.
    for (tries = 1; tries <= (cwd_sure ? 1 : 2); tries++) {
      t = (tries == 1) ? resolve(p[i]) : p[i]
      r = target_risk(t)
      if (rank(r) > rank(best)) { best = r; risk_word = t }
    }
  }
  return best
}

function rank(r) { return (r == "") ? 0 : index(" system ask work home deny", " " r) }

function report_target(risk, word) {
  if (risk == "deny" || risk == "home")
    flag("deny", "Recursive delete of a root, home, or system directory (" printable(word) ") is blocked. Name the exact subdirectory instead.")
  else if (risk == "ask")
    flag("ask", "Recursive delete of a broad target (" printable(word) "). An unset variable or a wrong working directory would remove far more than intended. List it with ls first, then name the exact folder.")
  else if (risk == "work")
    flag("ask", "This deletes the project folder, the folder Claude is working in, or one that contains it (" printable(word) "). Uncommitted work and the local git history go with it. Name the exact subfolder instead.")
  else if (risk == "system")
    flag("ask", "Recursive delete inside a system directory (" printable(word) "). It removes installed software, its settings, or its data. Use the package manager, or move the folder aside with mv first.")
}

function check_targets(w, i, n, what,    risk, literal, is_ps) {
  literal = 0; is_ps = (what == "cmd")
  for (; i <= n; i++) {
    if (w[i] == "--") { literal = 1; continue }
    if (!literal && w[i] ~ /^-/) continue
    if (!literal && w[i] ~ /^\/[a-zA-Z]$/ && what == "cmd") continue
    risk = word_risk(w[i], is_ps)
    if (what != "mode") report_target(risk, risk_word)
    else if (risk == "deny")
      flag("deny", "Recursive permission change on a root or system directory (" printable(risk_word) ") can make the system unusable. Name the exact subdirectory instead.")
    else if (risk == "home")
      flag("ask", "Recursive permission change on a whole home directory (" printable(risk_word) "). This breaks SSH keys and private files; name the subfolder instead.")
  }
}

# `find <paths> ... -delete`. A filter such as -name makes it routine cleanup, except on / or home.
function check_find(w, i, n, narrowed,    risk, paths) {
  if (has(w, i, n, "^-(i?name|i?path|i?wholename|i?regex|i?lname|[acm]time|[acm]min|newer.*|size|empty|user|group|uid|gid|nouser|nogroup|perm)$")) narrowed = 1
  while (i <= n && w[i] ~ /^-[HLP]$/) i++
  for (paths = 0; i <= n && w[i] !~ /^[-(!]/; i++) {
    paths++
    risk = word_risk(w[i], 0)
    if (!narrowed || risk == "deny") report_target(risk, risk_word)
    else if (risk == "home")
      flag("ask", "This deletes every match in a whole home directory (" printable(risk_word) "). List the matches first by leaving out the delete.")
  }
  if (!paths && !narrowed) report_target(cwd == "" ? "ask" : word_risk(".", 0), ".")
}

# What the command after -exec or xargs does: "rm", "mode", or "".
function find_action(w, i, n,    name) {
  for (; i <= n; i++) {
    if (w[i] ~ /^(sudo|doas|env|command|busybox|xargs|nice|-.*)$/) continue
    name = base_name(w[i])
    if (name ~ /^(rm|unlink|shred|rimraf|rmdir)$/) return "rm"
    if (name ~ /^(chmod|chown|chgrp)$/) return "mode"
    if (name ~ /^(ba|z|da|k)?sh$/ && has(w, i + 1, n, "(^|[;&|] *)(sudo )?(rm|shred|unlink) ")) return "rm"
    return ""
  }
  return ""
}

# ---------------------------------------------------------------- one simple command

function check(w, i, n, is_ps, level,    moved, prog, skips_hooks, piped, valued) {
  moved = 1; skips_hooks = ("HUSKY" in var && var["HUSKY"] == "0"); piped = 0
  while (moved && i <= n) {
    moved = 0
    if (w[i] ~ /^[A-Za-z_][A-Za-z0-9_]*=/) {
      if (w[i] ~ /^(HUSKY=0|HUSKY_SKIP_HOOKS=1|LEFTHOOK=(0|false)|SKIP=.+)$/) skips_hooks = 1
      i++; moved = 1
    }
    else if (w[i] ~ /^(\{|\}|!|then|do|else|elif|if|while|until|command|builtin|exec|nohup|setsid|winpty|rtk|busybox|toybox)$/) {
      i++; moved = 1
      if (w[i - 1] == "rtk" && w[i] ~ /^(bypass|proxy)$/) i++
    }
    else if (w[i] ~ /^(sudo|doas|env|xargs|nice|ionice|stdbuf|timeout|time|watch)$/) {
      prog = w[i]; moved = 1
      valued = ""
      if (prog ~ /^(sudo|doas)$/) valued = "-[ugpCThUDR]"
      else if (prog == "env") valued = "-[uC]"
      else if (prog == "timeout") valued = "-[sk]"
      else if (prog == "stdbuf") valued = "-[ioe]"
      else if (prog == "ionice") valued = "-[cnpPu]"
      else if (prog == "xargs") valued = "-[nIPLsdaE]"
      else if (prog ~ /^(nice|watch)$/) valued = "-n"
      else if (prog == "time") valued = "-[fo]"
      if (prog == "env" && w[i + 1] == "-S") { scan(join_from(w, i + 2, n, " "), 0, level + 1); return }
      if (prog == "xargs") piped = 1
      i = skip_options(w, i + 1, n, valued)
      if (prog == "timeout") i++
    }
  }
  if (i > n) return
  prog = base_name(w[i])
  run_prog = (prog ~ /^(pushd|chdir|set-location|sl)$/) ? "cd" : prog
  run_from = i + 1
  if (w[i] == "$(curl)") { remote_code(); return }
  sub(/^\.\//, "", w[i])
  if (w[i] in saved) { remote_code(); return }
  dispatch(prog, w, i + 1, n, is_ps, level, skips_hooks, piped)
}

# Programs whose arguments are another command. Returns 1 when it has handled the command.
function check_wrapper(prog, w, i, n, is_ps, level,    j, first) {
  j = 0
  if (prog ~ /^(doppler|aws-vault|op|dotenv|chamber|infisical|mise|teleport|tsh)$/) j = after_dashes(w, i, n)
  else if (prog ~ /^(npx|bunx|pnpx|uvx)$/) j = skip_options(w, i, n, "-p|--package|--from|--with|--python")
  else if (prog == "wsl") j = skip_options(w, i, n, "-d|-u|--distribution|--user|--cd")
  else if (prog ~ /^(uv|poetry|pipenv|pdm|hatch|rye|pipx)$/ && w[i] == "run")
    j = skip_options(w, i + 1, n, "--extra|--group|--with|--python|-p|--env-file|--project|--directory|--package")
  else if (prog == "bundle" && w[i] == "exec") j = i + 1
  else if (prog == "direnv" && w[i] == "exec") j = i + 2
  else if (prog ~ /^python[0-9.]*$/ || prog == "py") {
    j = skip_options(w, i, n, "-m|-X|-W")
    if (j > i && w[j - 1] ~ /^(twine|build|flit|hatch|poetry|alembic|airflow|flask|esptool|espefuse)$/) j--
    else if (base_name(w[j]) != "manage.py") j = 0
  }
  else if (prog ~ /^(npm|pnpm|yarn|bun)$/) {
    first = skip_options(w, i, n, "--filter|-F|-C|--dir|--prefix|--workspace|-w|--cwd")
    if (prog == "yarn" && w[first] == "workspace") first += 2
    if (w[first] ~ /^(exec|dlx|x)$/) j = skip_options(w, first + 1, n, "-p|--package|-c|--call")
    else if (prog != "npm" && w[first] ~ /^(prisma|cdk|cdktf|wrangler|supabase|lerna|changeset|vsce|ovsx|sst|serverless|sls|drizzle-kit|alembic|sequelize|typeorm|knex|vercel|firebase|semantic-release|eas)$/) j = first
  }
  if (!j) return 0
  if (j <= n) {
    if (w[j] ~ /^[a-z@]/) sub(/@[^@\/]*$/, "", w[j])       # prisma@6
    check(w, j, n, is_ps, level)
  }
  return 1
}

# Deletes inside a container stay there, but a database client in it reaches real data.
function check_container(w, i, n, is_ps, level,    name) {
  for (; i <= n; i++) {
    name = base_name(w[i])
    if (name ~ /^(ba|da|z|a)?sh$/) {
      for (i++; i < n; i++) if (w[i] ~ /^-[a-z]*c$/) {
        if (w[i + 1] ~ /(^|[^a-z])(psql|mysql|mariadb|mongosh?|(redis|valkey|keydb)-cli|sqlite3|dropdb|prisma|artisan|rails|manage\.py)([^a-z]|$)/) scan(w[i + 1], 0, level + 1)
        return
      }
      return
    }
    if (name ~ /^(psql|mysql|mariadb|sqlite3|cockroach|clickhouse-client|cqlsh|mongosh?|(redis|valkey|keydb)-cli|dropdb|mysqladmin|npx|prisma|php|artisan|rails|rake|bundle|python[0-9.]*|manage\.py)$/) {
      check(w, i, n, is_ps, level)
      return
    }
  }
}

function check_deletion(prog, w, i, n, is_ps, level, piped,    j, recursive, p, count_p, from, what) {
  recursive = has(w, i, n, "^(--recursive|-[a-zA-Z]*[rR][a-zA-Z]*)$") && prog == "rm"
  if (is_ps || prog != "rm")
    for (j = i; j <= n; j++)
      if (tolower(w[j]) ~ /^-r(e(c(u(r(s(e)?)?)?)?)?)?(:\$true)?$/ || (prog ~ /^(rd|rmdir|del|erase)$/ && tolower(w[j]) ~ /^\/+s$/)) recursive = 1
  if (recursive) check_targets(w, i, n, (is_ps || prog != "rm") ? "cmd" : "rm")

  # `find / | xargs rm` and `Get-ChildItem C:\ -Recurse | Remove-Item` take targets from the pipe.
  if (source[level] == "" || !(piped || is_ps)) return
  count_p = split(source[level], p, "\n")
  from = p[1]
  if (from == "find" && piped) check_find(p, 2, count_p, filtered[level])
  else if (from == "git" && piped && !filtered[level] && p[2] == "ls-files") {
    for (j = 3; j <= count_p; j++) if (p[j] !~ /^-/ || p[j] ~ /^(-d|--deleted)$/) return
    flag("ask", "This deletes every file git lists here, and uncommitted edits cannot be restored. Look at the list first, then name the files.")
  }
  else if (from ~ /^(echo|printf)$/ && piped && recursive) check_targets(p, 2, count_p, "rm")
  else if (from == "ls" && piped && recursive) {
    for (j = 2; j <= count_p; j++) if (p[j] !~ /^-/) {
      what = 1
      if (!filtered[level] || rank(word_risk(p[j], 0)) >= rank("home")) report_target(word_risk(p[j], 0), risk_word)
    }
    if (!what && !filtered[level]) report_target("ask", ".")
  }
  else if (is_ps && from ~ /^(get-childitem|gci|dir|ls|get-item|gi)$/) {
    for (j = 2; j <= count_p; j++) {
      p[j] = tolower(p[j])
      if (p[j] ~ /^-rec?u?r?s?e?$/ || p[j] == "-r") recursive = 1
      if (p[j] ~ /^-(filter|include)$/) return
    }
    if (recursive && has(p, 2, count_p, "^[^-]")) check_targets(p, 2, count_p, "rm")
    else if (recursive) report_target("ask", ".")
  }
}

# ---------------------------------------------------------------- code from the network

function is_local(url) { return url ~ /^(https?:\/\/)?(localhost|127\.|0\.0\.0\.0|\[::1\]|host\.docker\.internal)/ }

function has_local_url(w, i, n) {
  for (; i <= n; i++) if (is_local(w[i])) return 1
  return 0
}

function check_download(prog, w, i, n, is_ps, level,    j, file, text, erase) {
  if (is_ps) ps_downloads = 1
  if (!has_local_url(w, i, n)) got[level] = "curl"
  file = out_file[level]; text = ""; erase = 0
  for (j = i; j <= n; j++) {
    if ((prog == "curl" && w[j] ~ /^(-[a-zA-Z]*o|--output)$/) || (prog == "wget" && w[j] ~ /^(-[a-zA-Z]*O|--output-document)$/) || tolower(w[j]) == "-outfile") file = w[j + 1]
    else if (prog == "curl" && w[j] ~ /^(-[a-zA-Z]*O[a-zA-Z]*|--remote-name)$/) file = "url"
    else if (w[j] ~ /^(-X|--request)$/) erase = (toupper(w[j + 1]) == "DELETE")
    else if (toupper(w[j]) ~ /^(-XDELETE|--REQUEST=DELETE)$/) erase = 1
    if (w[j] ~ /^(https?:\/\/|[a-z0-9.-]+\.[a-z]+\/)/) text = w[j]
  }
  if (prog == "wget" && file == "") file = "url"
  if (file == "url") { file = text; sub(/[?#].*$/, "", file); sub(/^.*\//, "", file) }
  if (file != "" && file != "-" && got[level] != "") { sub(/^\.\//, "", file); saved[file] = 1 }

  if (erase && text ~ /^https?:\/\/([a-z0-9.-]*\.)?(api\.(github|cloudflare|digitalocean|vercel|heroku|supabase|render|netlify|planetscale|stripe|linode|vultr|machines|hetzner|ngrok|fly)\.[a-z]+|googleapis\.com|amazonaws\.com|management\.azure\.com|console\.neon\.tech|backboard\.railway\.[a-z]+)(\/|$)/)
    flag("ask", "This sends a DELETE request to a hosting provider. What it removes is gone at once, often with its backups. Read the resource with a GET request first and confirm it is the right one.")
  else if (!is_local(text) && has(w, i, n, "mutation.*([a-z]Delete|[a-z]Destroy|[^a-zA-Z](delete|destroy|drop)[A-Z][A-Za-z]*) *\\("))
    flag("ask", "This GraphQL mutation deletes something on a remote service. Query the object first and confirm it is the right one.")
}

# True when this program would run what was downloaded: a pipe, <(curl ...), or a saved file.
function runs_download(w, i, n, level,    first, p, count_p) {
  for (first = i; first <= n && w[first] ~ /^-./; first++) ;
  if (pending[level] && (first > n || w[first] == "-")) return 0        # the heredoc is the program
  if (first <= n) {
    sub(/^\.\//, "", w[first])
    if (w[first] == "<(curl)" || (w[first] in saved)) return 1
    if (w[first] != "-" && !has(w, i, n, "^-s$")) return 0
  }
  if (source[level] !~ /^(curl|wget)(\n|$)/) return 0
  count_p = split(source[level], p, "\n")
  return !has_local_url(p, 2, count_p)
}

# ---------------------------------------------------------------- code in other languages

# Finds deletes and shell calls with a literal argument in python -c, node -e, and the like.
function check_code(text, level,    rest, call, arg) {
  if (level > 5) return
  rest = text
  while (match(rest, /(rmtree|rmSync|rmdirSync|removeSync|emptyDirSync|remove_tree|remove_dir_all|rm_rf|rm_r|rimraf|\.rm)[( ][^"'()]*(\([^"'()]*)?["'][^"']+["']/)) {
    call = substr(rest, RSTART, RLENGTH); rest = substr(rest, RSTART + RLENGTH)
    arg = call; sub(/^[^"']*["']/, "", arg); sub(/["']$/, "", arg)
    if (call !~ /(join|resolve)\(/) report_target(target_risk(resolve(arg)), arg)
  }
  if (text ~ /(rmtree|rmSync|rmdirSync|removeSync|rm_rf)\([ ]*((pathlib\.)?Path\.home\(\)|os\.homedir\(\)|homedir\(\)|(os\.)?environ\[["']HOME["']\]|process\.env\.HOME|Dir\.home)[ ]*[,)]/) report_target("home", "~")
  rest = text
  while (match(rest, /(os\.system|os\.popen|subprocess\.[a-zA-Z_]+|execSync|spawnSync|execFileSync|exec|system)\([ ]*(\[[^]]*\]|"[^"]*"|'[^']*')/)) {
    call = substr(rest, RSTART, RLENGTH); rest = substr(rest, RSTART + RLENGTH)
    sub(/^[^(]*\([ ]*/, "", call)
    if (call ~ /^\[/) gsub(/["'][ ]*,[ ]*["']/, " ", call)
    gsub(/^\[?[ ]*["']|["'][ ]*\]?$/, "", call)
    scan(call, 0, level + 1)
  }
}

# ---------------------------------------------------------------- what each program does

function dispatch(prog, w, i, n, is_ps, level, skips_hooks, piped,    j, text) {
  if (run_prog == "cd") { change_folder(w, i, n, is_ps); return }
  if (prog == "set") { if (has(w, i, n, "^-[a-z]*e")) errexit = 1; return }
  if (prog ~ /^(export|declare|local|readonly|typeset)$/) {
    for (j = i; j <= n; j++) if (w[j] ~ /^[A-Za-z_][A-Za-z0-9_]*=/) assign(w[j], 0)
    return
  }
  if (prog ~ /^(read|unset)$/) { for (j = i; j <= n; j++) delete var[w[j]]; return }

  if (prog ~ /^(ba|z|da|k|fi)?sh$/ || prog == "su") {
    for (j = i; j < n; j++) if (w[j] ~ /^-[a-z]*c$/) { scan(substitute(w[j + 1], 0, 0), 0, level + 1); return }
    if (prog == "su") return
    if (runs_download(w, i, n, level)) { remote_code(); return }
    if (i <= n && !has(w, i, n, "^-s$") && has(w, i, n, "^[^-]")) return
    # No script argument: it runs what arrives on stdin.
    if (pending[level]) wants[level] = "sh"
    text = here[level]
    if (source[level] ~ /^(echo|printf)\n/) { text = source[level]; sub(/^[a-z]+\n/, "", text); gsub(/\n/, " ", text) }
    if (text != "") scan(text, 0, level + 1)
    return
  }
  if (prog ~ /^(source|\.)$/) { if (i <= n && runs_download(w, i, i, level)) remote_code(); return }
  if (prog == "eval") { scan(expand(join_from(w, i, n, " "), is_ps), is_ps, level + 1); return }
  if (prog ~ /^(iex|invoke-expression)$/) {
    ps_invokes = 1
    if (i <= n) scan(join_from(w, i, n, " "), 1, level + 1)
    return
  }
  if (prog == "ssh") {
    j = skip_options(w, i, n, "-[bcDEeFIiJLlmOopQRSWw]") + 1
    text = join_from(w, j, n, " ")
    if (pending[level] && text ~ /^((ba|z)?sh( -s.*)?)?$/) wants[level] = "sh"
    else if (text != "") scan(text, 0, level + 1)
    return
  }
  if (prog ~ /^(pwsh|powershell)$/) {
    for (j = i; j < n; j++) if (tolower(w[j]) ~ /^-c(ommand)?$/) { scan(join_from(w, j + 1, n, " "), 1, level + 1); return }
    return
  }
  if (prog == "cmd") {
    for (j = i; j < n; j++) if (tolower(w[j]) ~ /^\/+[ck]$/) { scan(join_from(w, j + 1, n, " "), 1, level + 1); return }
    return
  }
  if (prog ~ /^(curl|wget|irm|iwr|invoke-restmethod|invoke-webrequest)$/ || prog ~ /downloadstring$/) {
    check_download(prog, w, i, n, is_ps, level)
    return
  }
  if (check_wrapper(prog, w, i, n, is_ps, level)) return
  if (prog ~ /^(python[0-9.]*|py|node|nodejs|bun|deno|perl|ruby|php)$/) {
    if (runs_download(w, i, n, level) && !has(w, i, n, "^-[a-zA-Z]*[cemnprxE]$")) { remote_code(); return }
    for (j = i; j < n; j++) if (w[j] ~ /^(-[a-z]*[cepr]|--eval|--print|eval)$/) { check_code(w[j + 1], level); break }
    if (pending[level] && (i > n || w[i] == "-")) wants[level] = "code"
  }

  if (prog == "git") { check_git(w, i, n, level, skips_hooks); return }
  if (prog ~ /^(rm|remove-item|ri|rd|rmdir|del|erase)$/) { check_deletion(prog, w, i, n, is_ps, level, piped); return }
  if (prog == "rimraf") { check_targets(w, i, n, "rm"); return }
  if (prog ~ /^(mv|move-item|mi)$/) { check_move(w, i, n, is_ps); return }
  if (prog ~ /^(chmod|chown|chgrp)$/) {
    if (has(w, i, n, "^(--recursive|-[a-zA-Z]*R[a-zA-Z]*)$")) check_targets(w, i, n, "mode")
    return
  }
  if (prog == "find") {
    text = has(w, i, n, "^-delete$") ? "rm" : ""
    for (j = i; j < n; j++) if (w[j] ~ /^-(exec|execdir|ok|okdir)$/ && find_action(w, j + 1, n) != "") text = find_action(w, j + 1, n)
    if (text == "rm") check_find(w, i, n, 0)
    else if (text == "mode" && !has(w, i, n, "^-(i?name|i?path|user|group|uid|gid|nouser|nogroup)$")) {
      for (j = i; j <= n && w[j] !~ /^[-(!]/; j++) if (word_risk(w[j], 0) == "deny") check_targets(w, j, j, "mode")
    }
    return
  }
  if (prog == "rsync") {
    if (has(w, i, n, "^--del(ete.*)?$") && !has(w, i, n, "^(--dry-run|-[a-zA-Z]*n[a-zA-Z]*)$") && (text = word_risk(w[n], 0)) != "" && w[n] !~ /:/)
      flag("ask", "rsync --delete removes everything in the target (" printable(risk_word) ") that the source does not have. Run it with --dry-run first.")
    return
  }
  if (check_disk(prog, w, i, n)) return
  if (has(w, i, n, "^(--help|-help|--dry-run(=(client|server|true))?|--dryrun|--what-if)$")) return
  if (check_table(prog, w, i, n)) return
  if (check_chain(prog, w, i, n)) return
  if (check_cloud(prog, w, i, n, is_ps, level)) return
  if (check_database(prog, w, i, n, level)) return
  check_publish(prog, w, i, n)
}

# mv keeps the data, except when it goes to /dev/null. A home or a system folder that is gone from
# its place still breaks the machine.
function check_move(w, i, n, is_ps,    j, last, risk) {
  for (j = i; j <= n; j++) if (w[j] !~ /^-/) last = j
  if (w[last] == "/dev/null") {
    flag("ask", "Moving something to /dev/null loses it, and as root it replaces the null device. Delete the exact path with rm instead.")
    return
  }
  for (j = i; j < last; j++) {
    if (w[j] ~ /^-/) continue
    risk = word_risk(w[j], is_ps)
    if (risk == "deny") flag("deny", "Moving a root or system directory (" printable(risk_word) ") away makes the system unusable. Name the exact subdirectory instead.")
    else if (risk == "home") flag("ask", "This moves a whole home directory, or everything in it (" printable(risk_word) "). Programs that run now lose their settings and keys. Name the subfolder instead.")
  }
}

function check_disk(prog, w, i, n,    j, wipes) {
  if (prog == "dd") {
    if (has(w, i, n, "^of=/dev/(sd|hd|nvme|vd|disk|rdisk|mmcblk)")) flag("deny", "dd onto a block device destroys the disk contents.")
    return 1
  }
  if (prog == "shred") {
    if (has(w, i, n, "^/dev/[a-z]")) flag("deny", "This overwrites a whole device. Run it yourself outside the agent if it is intended.")
    else flag("ask", "shred overwrites a file so that no tool can bring it back. Use rm, or move it aside, unless that is the point.")
    return 1
  }
  if (prog ~ /^mkfs/ || prog == "mke2fs") {
    # Formatting an image file is ordinary; formatting a device is not.
    j = has(w, i, n, "^/dev/") && !has(w, i, n, "^/dev/loop")
    if (j) wipes = 1
    else if (has(w, i, n, "\\$")) flag("ask", "This formats whatever that variable holds. Print it first, and write the path into the command.")
    if (!wipes) return 1
  }
  if (prog ~ /^(wipefs|blkdiscard|format-volume|clear-disk|initialize-disk)$/ \
      || (prog == "format" && has(w, i, n, "^[A-Za-z]:$")) \
      || (prog == "diskutil" && has(w, i, n, "^(erase|partitionDisk|zeroDisk|secureErase)")) \
      || (prog == "parted" && has(w, i, n, "^(mklabel|mktable|rm)$")) \
      || (prog == "sgdisk" && has(w, i, n, "^(-[a-zA-Z]*[zZo]|--zap.*|--clear)$")) \
      || (prog == "cryptsetup" && has(w, i, n, "^(luksFormat|luksErase|erase)$")) \
      || (prog == "nvme" && w[i] ~ /^(format|sanitize)$/) \
      || (prog == "mdadm" && has(w, i, n, "^--zero-superblock$")) \
      || (prog ~ /^(zpool|zfs)$/ && w[i] == "destroy")) wipes = 1
  if (!wipes) return 0
  flag("deny", "Formatting or wiping a disk cannot be undone. Run it yourself outside the agent if it is intended.")
  return 1
}

function check_cloud(prog, w, i, n, is_ps, level,    j) {
  if (prog ~ /^(terraform|tofu|terragrunt|pulumi|cdk|cdktf|sst|flyctl|fly|heroku)$/) {
    j = skip_options(w, i, n, "")
    if (w[j] ~ /^(plan|show|output|preview|diff)$/) return 1
    if (has(w, i, n, "^(--?destroy|destroy|[a-z-]+:(destroy|reset))$") || (w[j] == "state" && w[j + 1] ~ /^(rm|push)$/) || (w[j] == "workspace" && w[j + 1] == "delete") || (prog == "pulumi" && w[j] == "stack" && w[j + 1] == "rm") || (prog == "sst" && w[j] == "remove"))
      flag("ask", "This destroys provisioned infrastructure or its recorded state. Review the plan output and confirm the workspace or stack.")
    else if ((has(w, i, n, "^apply$") && has(w, i, n, "^--?auto-approve(=true)?$")) \
        || (prog == "pulumi" && w[j] ~ /^(up|update|refresh)$/ && has(w, i, n, "^(--yes|-[a-z]*y)$")) \
        || (prog == "cdk" && w[j] == "deploy" && has(w, i, n, "^(--require-approval=never|never)$")))
      flag("ask", "This applies infrastructure changes that nobody has read; one of them can replace or delete a database. Save the plan to a file, read what it destroys, then apply that file.")
    return 1
  }
  if (prog ~ /^(kubectl|oc|k3s|microk8s)$/) {
    if (prog ~ /^(k3s|microk8s)$/ && w[i] == "kubectl") i++
    j = skip_options(w, i, n, "-n|--namespace|--context|--kubeconfig|--cluster")
    if (w[j] == "exec") check_container(w, j + 1, n, is_ps, level)
    else if (w[j] == "delete" && has(w, j, n, "(^|,)(ns|namespaces?|projects?|pvc?|persistentvolumes?|persistentvolumeclaims?|crds?|customresourcedefinitions?)(,|/|$)|^(--all|-A|--all-namespaces)$"))
      flag("ask", "This deletes a whole namespace, volume, or every matching resource. Confirm the cluster context.")
    else if (w[j] == "delete" && has(w, j, n, "^(-[fk]|-[fk]=?.+|--(filename|kustomize)(=.*)?)$"))
      flag("ask", "This deletes every object in the manifest, volumes and namespaces included. List them first with kubectl get -f, and confirm the cluster context.")
    else if (w[j] == "replace" && has(w, j, n, "^--force$"))
      flag("ask", "A forced replace deletes the object and creates it again, so its pods stop and its volume claims can be lost. Use kubectl apply, or confirm the cluster context.")
    return 1
  }
  if (prog == "helm") {
    j = skip_options(w, i, n, "-n|--namespace|--kube-context")
    if (w[j] ~ /^(uninstall|delete)$/) flag("ask", "This removes a Helm release and what it deployed. Confirm the cluster context and namespace.")
    return 1
  }
  if (prog == "aws") {
    if ((has(w, i, n, "^s3$") && (has(w, i, n, "^rb$") || (has(w, i, n, "^rm$") && has(w, i, n, "^--recursive$")))) || has(w, i, n, "^(delete-(db|table|bucket|stack|cluster|user|role|file-system|volume|snapshot|secret|repository|function|log-group|hosted-zone|cache-cluster|replication-group|backup|objects?$|global-|serverless-cache|keyspace|domain|stream|delivery-stream|queue|nodegroup|service|parameters?$|vault|recovery-point|organization|account$|vpc$|distribution|rest-api|api$|state-machine|environment|application|fleet|warehouse|workgroup|namespace|key-pair|certificate|image|ledger|graph$|instance$|server$)|terminate-|schedule-key-deletion|purge-queue|batch-delete-(image|table)|deregister-image|empty-bucket)"))
      flag("ask", "This permanently deletes cloud resources or data. Confirm the account, region, and backups.")
    return 1
  }
  if (prog ~ /^(gcloud|az|gsutil)$/) {
    if (has(w, i, n, "^(delete|delete-batch|purge)$") || (has(w, i, n, "^rm$") && (has(w, i, n, "^(-r|-R|--recursive|-a)$") || has(w, i, n, "^gs://.*[*]"))) || (prog == "gsutil" && has(w, i, n, "^rb$")))
      flag("ask", "This permanently deletes cloud resources. Confirm the project or subscription.")
    return 1
  }
  if (prog == "gh") {
    i = skip_options(w, i, n, "-R|--repo")
    if (w[i] ~ /^(repo|release|secret|variable|issue|gist|project|codespace|cs)$/ && w[skip_options(w, i + 1, n, "-R|--repo")] ~ /^(delete|delete-asset)$/)
      flag("ask", "This deletes a GitHub " (w[i] == "cs" ? "codespace" : w[i]) " for good. Confirm the exact target.")
    else if (w[i] == "pr" && w[i + 1] == "merge" && has(w, i, n, "^--admin$"))
      flag("ask", "This merges past the branch's required checks and reviews. Fix what blocks the merge, or confirm the bypass.")
    else if (w[i] == "repo" && w[i + 1] == "edit" && join_from(w, i, n, " ") ~ /--visibility[= ]public/)
      flag("ask", "This makes the repository public, with its whole history. Scan the history for credentials first.")
    else if (w[i] == "api")
      for (; i <= n; i++) if (toupper(w[i]) ~ /^(-XDELETE|--METHOD=DELETE)$/ || (w[i] ~ /^(-X|--method)$/ && toupper(w[i + 1]) == "DELETE"))
        flag("ask", "This sends a DELETE request to the GitHub API. Confirm the exact target.")
    return 1
  }
  if (prog ~ /^(docker|podman|nerdctl|docker-compose|podman-compose)$/) {
    j = skip_options(w, i, n, "-H|--host|-c|--context|-f|--file|-p|--project-name|--profile|--env-file")
    if (w[j] == "compose") { j = skip_options(w, j + 1, n, "-f|--file|-p|--project-name|--profile|--env-file"); prog = "docker-compose" }
    if (w[j] ~ /^(exec|run)$/ || (w[j] == "container" && w[j + 1] == "exec")) { check_container(w, j + 1, n, is_ps, level); return 1 }
    if ((w[j] == "system" && w[j + 1] == "prune" && has(w, j, n, "^(-[af]*a[af]*|--all|--volumes)(=true)?$")) || (w[j] == "volume" && w[j + 1] ~ /^(rm|remove|prune)$/) || (prog ~ /compose$/ && w[j] == "down" && has(w, j, n, "^(-[a-z]*v[a-z]*|--volumes)(=true)?$")) \
        || (prog == "podman" && ((w[j] == "system" && w[j + 1] == "reset") || (w[j] == "machine" && w[j + 1] ~ /^(rm|reset)$/))))
      flag("ask", "This removes container volumes or all unused images; volume data is not recoverable. Run docker volume ls first and save what you need.")
    else if ((w[j] == "push" || (w[j] ~ /^(buildx|build)$/ && has(w, j, n, "^--push$"))) && !has(w, j, n, "^(localhost|127\\.0\\.0\\.1|kind-registry|registry\\.local)(:[0-9]+)?/"))
      flag("ask", "Pushing an image replaces the tag for everyone who pulls it. Confirm the registry, the tag, and that no secret is in a layer.")
    return 1
  }
  return 0
}

function check_database(prog, w, i, n, level,    j, text) {
  if (prog == "dropdb" || (prog == "mysqladmin" && has(w, i, n, "^drop$"))) {
    flag("ask", "This drops an entire database. Confirm the target and that a backup exists.")
    return 1
  }
  text = join_from(w, i, n, " ")
  if (prog ~ /^(redis-cli|valkey-cli|keydb-cli)$/) {
    j = skip_options(w, i, n, "-[hpsanui]|--user|--pass|--cacert|--cert|--key|--sni")
    check_flush(join_from(w, j, n, " "))
    check_flush(here[level])
    if (before[level] != "") { text = before[level]; sub(/^(echo|printf|Write-Output)\n(-[a-zA-Z]+\n)*/, "", text); check_flush(text) }
    if (pending[level]) wants[level] = "redis"
    return 1
  }
  if (prog ~ /^(nc|ncat|netcat|telnet)$/ && (before[level] "\n" here[level]) ~ /(^|[^a-z_])flush_all([^a-z_]|$)/) { reset_database(); return 1 }
  if (prog ~ /^(psql|mysql|mariadb|sqlite3|sqlcmd|duckdb|cockroach|clickhouse-client|clickhouse|supabase|wrangler|turso|cqlsh|snowsql|snow|bq|usql|pgcli|mycli|sqlplus|trino|presto|beeline|hive|spark-sql)$/) {
    # Only what reaches the client counts: its arguments, a here-string, a pipe, or a heredoc.
    for (j = i; j <= n; j++) check_sql(w[j])
    check_sql(here[level])
    if (before[level] != "") { j = before[level]; sub(/^(echo|printf|Write-Output)\n/, "", j); check_sql(j) }
    if (pending[level]) wants[level] = "db"
    if (prog == "supabase" && text ~ /(^| )db reset( |$)/ && text ~ /--(linked|db-url)/) reset_database()
    return 1
  }
  if ((prog == "prisma" && text ~ /(^| )(migrate reset|db push .*--force-reset)( |$)/) \
      || (prog ~ /^(rails|rake)$/ && has(w, i, n, "^db:(drop|reset|migrate:reset)(:|$)")) \
      || ((prog == "php" || prog == "artisan") && has(w, i, n, "^(migrate:(fresh|refresh|reset)|db:wipe)$")) \
      || (prog == "manage.py" && w[i] ~ /^(flush|reset_db)$/) \
      || (prog ~ /^(mongo|mongosh)$/ && text ~ /dropDatabase\(|\.drop\(|deleteMany\( *\{ *\} *\)/)) {
    reset_database()
    return 1
  }
  return 0
}

# FLUSHALL or FLUSHDB as a command of its own, or called from a Lua script; not as a key or a value.
function check_flush(s,    n, i, line) {
  s = tolower(s)
  if (s ~ /call\( *["']flush(all|db)/) { reset_database(); return }
  gsub(/\\[rn]/, "\n", s)
  n = split(s, line, "\n")
  for (i = 1; i <= n; i++) if (line[i] ~ /^[ \t"']*flush(all|db)([ \t\r"']|$)/) { reset_database(); return }
}

function reset_database() {
  flag("ask", "This erases every record in the database it points to. Confirm which database that is and that a backup exists.")
}

function check_publish(prog, w, i, n,    j) {
  if (prog ~ /^gradlew?$/) {
    for (; i <= n; i++) if (w[i] ~ /^[:A-Za-z0-9_-]*publish[A-Za-z]*$/ && w[i] !~ /MavenLocal$/) j = 1
    if (j) publishes()
    return
  }
  if (prog !~ /^(npm|pnpm|yarn|bun|cargo|poetry|uv|gem|twine|dotnet|deno|jsr|flit|hatch|changeset|lerna|vsce|ovsx)$/ || has(w, i, n, "^-n$")) return
  j = skip_options(w, i, n, "--filter|-F|-C|--dir|--prefix|--workspace|-w|--cwd|-p|--package|--manifest-path")
  if (prog == "yarn" && w[j] == "workspace") j += 2
  # `dotnet publish` only builds into a folder.
  if ((w[j] ~ /^(publish|unpublish)$/ && prog != "dotnet") || (prog == "cargo" && w[j] == "yank") || (prog == "gem" && w[j] ~ /^(push|yank)$/) || (prog == "twine" && w[j] == "upload") || (prog == "yarn" && w[j] == "npm" && w[j + 1] == "publish") || (prog == "dotnet" && w[j] == "nuget" && w[j + 1] == "push"))
    publishes()
}

function publishes() {
  flag("ask", "Publishing to or removing from a public registry cannot be fully undone. Confirm the version and registry, or run with --dry-run first.")
}

# ---------------------------------------------------------------- git

# True if `git commit` gets -n or --no-verify as an option, not as the text of a message.
function commit_skips_hooks(w, i, n,    k, c) {
  for (; i <= n; i++) {
    if (w[i] == "--") return 0
    if (w[i] == "--no-verify") return 1
    if (w[i] ~ /^--(message|file|author|date|template|reuse-message|reedit-message|fixup|squash|trailer|cleanup)$/) { i++; continue }
    if (w[i] !~ /^-[a-zA-Z]/) continue
    for (k = 2; k <= length(w[i]); k++) {
      c = substr(w[i], k, 1)
      if (c == "n") return 1
      if (c ~ /[uS]/) break
      if (c ~ /[mFCct]/) { if (k == length(w[i])) i++; break }
    }
  }
  return 0
}

# A path that holds more than one file: a folder, a glob, or everything. A name without a dot
# is taken for a folder, except names such as Makefile.
function broad_path(p) {
  if (p ~ /^(\.|\.\/|:\/|\*)$/ || p ~ /\/$/ || p ~ /[*?]/) return 1
  gsub(/\\/, "/", p); sub(/^.*\//, "", p)
  return p !~ /\./ && p !~ /^[A-Z]/ && p !~ /^\$/ && p != "go" && p != ""
}

# `git clean -xdf node_modules dist` names nothing but build output.
function only_generated(w, i, n,    named) {
  for (; i <= n; i++) {
    if (w[i] ~ /^-/) continue
    if (w[i] !~ /(^|\/)(node_modules|dist|build|out|target|coverage|\.next|\.turbo|\.cache|\.svelte-kit|\.nuxt|__pycache__)\/?$/) return 0
    named = 1
  }
  return named
}

function check_git(w, i, n, level, skips_hooks,    sub_cmd, everything, forced, j, paths) {
  while (i <= n && w[i] ~ /^-/) {
    if (w[i] == "-c" && tolower(w[i + 1]) ~ /^core\.hookspath=/) skips_hooks = 1
    if (w[i] == "-c" && tolower(w[i + 1]) == "clean.requireforce=false") forced = 1
    if (w[i] ~ /^(-C|-c|--git-dir|--work-tree|--namespace)$/) i++
    i++
  }
  if (i > n) return
  sub_cmd = w[i]; i++
  everything = "^(\\.|\\./|:/|\\*)$"

  if (sub_cmd == "clean") {
    if ((forced || long_option(w, i, n, "force", 1) || has(w, i, n, "^-[a-zA-Z]*f[a-zA-Z]*$")) && !long_option(w, i, n, "dry-run", 1) && !has(w, i, n, "^-[a-zA-Z]*n[a-zA-Z]*$"))
      if (!only_generated(w, i, n)) flag("ask", "git clean deletes untracked files that git cannot restore. Preview with git clean -n first.")
    return
  }
  forced = has(w, i, n, "^-f$") || long_option(w, i, n, "force", sub_cmd == "checkout" ? 1 : 5)

  if (sub_cmd == "push" && !has(w, i, n, "^(--dry-run|-n)$")) {
    if (has(w, i, n, "^(--force|-[a-zA-Z]*f[a-zA-Z]*|--mirror)$") || has(w, i, n, "^\\+"))
      flag("ask", "Force-push overwrites remote history. Prefer --force-with-lease, and confirm nobody else has pushed to this branch.")
    else if (has(w, i, n, "^--force-with-lease") && has(w, i, n, "^(main|master|HEAD:main|HEAD:master)$"))
      flag("ask", "This rewrites the history of the default branch. Confirm that is intended.")
    else if (has(w, i, n, "^(--prune|-d)$") || long_option(w, i, n, "delete", 3) || has(w, i, n, "^:."))
      flag("ask", "This deletes a branch or tag on the remote. Confirm the exact ref.")
  }
  else if (sub_cmd == "reset" && long_option(w, i, n, "hard", 2))
    flag("ask", "git reset --hard discards uncommitted work permanently. Run git stash first, or confirm the tree is clean.")
  else if ((sub_cmd == "checkout" && (has(w, i, n, everything) || forced)) \
      || (sub_cmd == "switch" && (forced || long_option(w, i, n, "discard-changes", 3))) \
      || (sub_cmd == "restore" && has(w, i, n, everything) && (!has(w, i, n, "^(--staged|-S)$") || has(w, i, n, "^(--worktree|-W)$"))))
    flag("ask", "This overwrites every uncommitted change in the working tree. Name the files, or stash first.")
  else if (sub_cmd == "clone") cloned = 1                 # nothing of yours is in a fresh clone
  else if (sub_cmd ~ /^(checkout|restore)$/ && !cloned && !has(w, i, n, "^(-p|--patch|--ours|--theirs|--conflict.*|-b|-B|--orphan)$")) {
    if (sub_cmd == "restore" && has(w, i, n, "^(--staged|-S)$") && !has(w, i, n, "^(--worktree|-W)$")) return
    paths = after_dashes(w, i, n)
    if (!paths) paths = (sub_cmd == "restore") ? skip_options(w, i, n, "-s|--source") : 0
    for (j = i; j <= n; j++) {
      if (paths ? (j < paths || !broad_path(w[j])) : w[j] !~ /^[^-].*\/$/) continue
      flag("ask", "This discards every uncommitted edit under " printable(w[j]) ", and git cannot bring them back. Look at git diff for that path first, or stash it.")
    }
  }
  else if (sub_cmd == "rm" && has(w, i, n, everything) && has(w, i, n, "^(--force|-[a-z]*f[a-z]*)$") && !has(w, i, n, "^--cached$"))
    flag("ask", "This deletes every tracked file, including uncommitted changes. Name the files, or stash first.")
  else if (sub_cmd == "branch" && (has(w, i, n, "^-[a-zA-Z]*D") || (has(w, i, n, "^(-d|--delete)$") && forced)))
    flag("ask", "git branch -D deletes a branch even if it is unmerged. Confirm its commits exist elsewhere.")
  else if (sub_cmd == "branch" && forced)
    flag("ask", "This moves a branch and can leave its commits without a name. Note the current commit first.")
  else if (sub_cmd == "stash" && w[i] ~ /^(drop|clear)$/)
    flag("ask", "This permanently deletes stashed work. Check git stash list and git stash show -p first.")
  else if (sub_cmd == "update-ref" && has(w, i, n, "^(-d|--delete)$"))
    flag("ask", "This deletes a ref without asking whether its commits are merged. Note the commit it points to first.")
  else if (sub_cmd ~ /^(filter-branch|filter-repo)$/ || (sub_cmd == "reflog" && w[i] ~ /^(expire|delete)$/) || (sub_cmd == "gc" && join_from(w, i, n, " ") ~ /--prune[= ](now|all)/) || (sub_cmd == "prune" && !has(w, i, n, "^(-n|--dry-run)$")))
    flag("ask", "This rewrites history or removes the objects needed to recover from a mistake. Take a mirror clone first.")
  else if (sub_cmd == "worktree" && w[i] == "remove" && forced)
    flag("ask", "Forced worktree removal deletes its uncommitted changes. Commit or stash them in that worktree first.")
  else if (sub_cmd == "submodule" && w[i] == "foreach") {
    i = skip_options(w, i + 1, n, "")
    scan(join_from(w, i, n, " "), 0, level + 1)
  }

  if ((sub_cmd ~ /^(commit|push|merge|rebase|am|cherry-pick|revert)$/ && skips_hooks) \
      || (sub_cmd ~ /^(push|merge|rebase|am)$/ && has(w, i, n, "^--no-verify$")) \
      || (sub_cmd == "commit" && commit_skips_hooks(w, i, n)) \
      || (sub_cmd == "config" && has(w, i, n, "^core\\.[hH]ooks[pP]ath$") && has(w, i, n, "^/dev/null$")))
    flag("ask", "This skips the repository's git hooks. Fix what the hook reports, or confirm the bypass.")
}
