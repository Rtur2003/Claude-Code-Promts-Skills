# Classifies a shell command by what it would execute, not by substring.
# classify(command, is_ps) sets `verdict` to "deny", "ask", or "" and `reason` to why.
#
# It tokenizes quotes, separators, $(...), heredocs, redirects, and `bash -c "..."`, then
# checks each simple command's argv. So `git push origin main --force` is caught, and
# `git commit -m "document rm -rf /"` is not.
#
# Needs shell-text.awk. is_ps=1 switches to PowerShell quoting (backslash is literal, backtick escapes, @'...'@).
#
# Per nesting level: count[] words so far, redirect[] says the next word is a redirect
# target, here[] is the <<< text, before[] is the command piped into this one, and wants[]
# is "sh" or "db" when a heredoc body will be run as shell or SQL.

function classify(command, is_ps) {
  verdict = ""; reason = ""
  scan(command "\n", is_ps, 0)
}

function flag(level, why) {
  if (verdict == "deny" || (verdict == "ask" && level == "ask")) return
  verdict = level
  reason = why
}

# ---------------------------------------------------------------- reading the shell

# Ends a word: an argument, a redirect target, or the text of a <<< here-string.
function add_word(w, word, level) {
  if (redirect[level] == ">") {
    if (word ~ /^\/dev\/(sd|hd|nvme|vd|disk|mmcblk)/)
      flag("deny", "Writing directly to a block device destroys the disk contents.")
  }
  else if (redirect[level] == "<<<") here[level] = word
  else if (redirect[level] == "") w[++count[level]] = word
  redirect[level] = ""
}

function end_command(w, sep, is_ps, level) {
  redirect[level] = ""
  if (count[level] == 0) return
  check(w, 1, count[level], is_ps, level)
  before[level] = (sep == "|") ? join_from(w, 1, count[level], "\n") : ""
  here[level] = ""
  count[level] = 0
  split("", w)
}

function scan(s, is_ps, level,    i, c, d, q, cur, started, w, end, esc, marks, m, mark, tabs, inner) {
  if (level > 6) return
  count[level] = 0; redirect[level] = ""; here[level] = ""; before[level] = ""; wants[level] = ""; pending[level] = 0
  cur = ""; started = 0; q = ""; marks = 0
  esc = is_ps ? "`" : "\\"
  for (i = 1; i <= length(s); i++) {
    c = substr(s, i, 1)

    if (q == "'") {
      if (c == "'") q = ""; else cur = cur c
      continue
    }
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
      cur = cur (inner ~ /^[ \t]*(pwd|git rev-parse --show-toplevel)[ \t]*$/ ? "$PWD" : "$()")
      started = 1; i = end
      continue
    }
    if (c == "`" && !is_ps) {
      end = index(substr(s, i + 1), "`")
      if (end > 0) {
        scan(substr(s, i + 1, end - 1), is_ps, level + 1)
        cur = cur "$()"; started = 1; i += end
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
    if (is_ps && c == "$" && substr(s, i + 1, 1) == "{" && (end = index(substr(s, i), "}"))) {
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
    if (c == "<" || c == ">" || (c == "&" && substr(s, i + 1, 1) == ">")) {
      if (is_ps && substr(s, i, 2) == "<#" && (end = index(substr(s, i), "#>"))) { i += end; continue }
      if (started && cur !~ /^[0-9*]$/) add_word(w, cur, level)
      cur = ""; started = 0
      if (substr(s, i, 3) == "<<<") { i += 2; redirect[level] = "<<<"; continue }
      if (substr(s, i, 2) == "<<" && !is_ps) {
        i = read_mark(s, i)
        mark[++marks] = here_mark; tabs[marks] = here_tabs; pending[level] = 1
        continue
      }
      if (substr(s, i + 1, 1) == "(") continue      # <(...) and >(...) hold a command
      redirect[level] = (c == "<") ? "<" : ">"
      while (substr(s, i + 1, 1) ~ /^[>&|]$/) i++
      continue
    }

    if (c ~ /[ \t\r]/) {
      if (started) { add_word(w, cur, level); cur = ""; started = 0 }
      continue
    }
    if (c ~ /[;|&()\n]/ || (is_ps && (c == "}" || (c == "{" && !started)))) {
      if (started) { add_word(w, cur, level); cur = ""; started = 0 }
      end_command(w, (c == "|" && substr(s, i + 1, 1) != "|") ? "|" : c, is_ps, level)
      if (c == "\n" && marks) {
        for (m = 1; m <= marks; m++) {
          end = skip_body(s, i, mark[m], tabs[m])
          if (!end) continue
          i = end
          if (wants[level] == "sh") scan(here_body, 0, level + 1)
          else if (wants[level] == "db") check_sql(here_body)
        }
        marks = 0; pending[level] = 0; wants[level] = ""
      }
      continue
    }
    cur = cur c; started = 1
  }
  if (started) add_word(w, cur, level)
  end_command(w, "", is_ps, level)
}

# ---------------------------------------------------------------- helpers

function join_from(w, i, n, sep,    out) {
  out = (i <= n) ? w[i] : ""
  for (i++; i <= n; i++) out = out sep w[i]
  return out
}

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
  if (s ~ /(^|[^a-z_])drop (database|schema|table|column|owned)/) return 1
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

# "deny" for system roots, "home" for a home directory, "ask" for broad or unset-variable
# targets, "" otherwise.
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
  if (low ~ /^~\/(documents|desktop|downloads|pictures|music|videos|movies|library|onedrive|projects|\.ssh|\.gnupg|\.aws|\.kube|\.config|\.local|\.local\/share|\.claude|appdata|appdata\/(local|roaming))$/) return "ask"
  if (p ~ /^\/(bin|boot|dev|etc|home|lib|lib64|mnt|opt|proc|root|sbin|srv|sys|usr|var|Users|System|Library|Applications|private|Volumes)$/) return "deny"
  if (p ~ /^\/(usr\/(bin|include|lib|lib64|libexec|local|local\/(bin|lib|share)|sbin|share)|var\/lib)$/) return "deny"
  if (p ~ /^\/var\/(db|log|mail|opt|spool|www)$/) return "ask"
  if (low ~ /^[a-z]:(\/(windows|users|program files( \(x86\))?|programdata))?$/) return "deny"
  if (low ~ /^[a-z]:\/windows\/(system32|syswow64|winsxs)(\/|$)/) return "deny"
  if (p == "." || p == ".." || p == "*" || p == ".*" || p ~ /^(\.\.\/)*\.\.$/ || p ~ /^\$\{?PWD\}?$/) return "ask"
  if (p ~ /(^|\/)\.git$/) return "ask"
  return ""
}

function report_target(risk, word) {
  if (risk == "deny" || risk == "home")
    flag("deny", "Recursive delete of a root, home, or system directory (" printable(word) ") is blocked. Name the exact subdirectory instead.")
  else if (risk == "ask")
    flag("ask", "Recursive delete of a broad target (" printable(word) "). Confirm the path; an unset variable or wrong working directory would remove far more than intended.")
}

function check_targets(w, i, n, what,    risk, literal) {
  literal = 0
  for (; i <= n; i++) {
    if (w[i] == "--") { literal = 1; continue }
    if (!literal && w[i] ~ /^-/) continue
    if (!literal && w[i] ~ /^\/[a-zA-Z]$/ && what == "cmd") continue
    risk = target_risk(w[i])
    if (what != "mode") report_target(risk, w[i])
    else if (risk == "deny")
      flag("deny", "Recursive permission change on a root or system directory (" printable(w[i]) ") can make the system unusable. Name the exact subdirectory instead.")
    else if (risk == "home")
      flag("ask", "Recursive permission change on a whole home directory (" printable(w[i]) "). This breaks SSH keys and private files; confirm the path.")
  }
}

# `find <paths> ... -delete`. A filter such as -name makes it routine cleanup, except on / or home.
function check_find(w, i, n,    filtered, risk, paths) {
  filtered = has(w, i, n, "^-(i?name|i?path|i?regex|[acm]time|[acm]min|newer|size|empty)$")
  while (i <= n && w[i] ~ /^-[HLP]$/) i++
  for (paths = 0; i <= n && w[i] !~ /^[-(!]/; i++) {
    paths++
    risk = target_risk(w[i])
    if (!filtered || risk == "deny") report_target(risk, w[i])
    else if (risk == "home")
      flag("ask", "This deletes every match in a whole home directory (" printable(w[i]) "). List the matches first by leaving out the delete.")
  }
  if (!paths && !filtered) report_target("ask", ".")
}

# ---------------------------------------------------------------- one simple command

function check(w, i, n, is_ps, level,    moved, prog, skips_hooks, piped, valued) {
  moved = 1; skips_hooks = 0; piped = 0
  while (moved && i <= n) {
    moved = 0
    if (w[i] ~ /^[A-Za-z_][A-Za-z0-9_]*=/) {
      if (w[i] ~ /^(HUSKY=0|HUSKY_SKIP_HOOKS=1|LEFTHOOK=(0|false)|SKIP=.+)$/) skips_hooks = 1
      i++; moved = 1
    }
    else if (w[i] ~ /^(\{|\}|!|then|do|else|elif|if|while|until|command|builtin|exec|nohup|setsid|winpty|rtk)$/) {
      i++; moved = 1
      if (w[i - 1] == "rtk" && w[i] ~ /^(bypass|proxy)$/) i++
    }
    else if (w[i] ~ /^(sudo|doas|env|xargs|nice|ionice|stdbuf|timeout|time)$/) {
      prog = w[i]; moved = 1
      valued = "-[ugkIPLsdaEpCThUDRcoeif]"
      if (prog == "nice" || prog == "xargs" || prog == "ionice") valued = "-[nIPLsdaEcp]"
      if (prog == "time") valued = "-[fo]"
      if (prog == "env" && w[i + 1] == "-S") { scan(join_from(w, i + 2, n, " "), 0, level + 1); return }
      if (prog == "xargs") piped = 1
      i = skip_options(w, i + 1, n, valued)
      if (prog == "timeout") i++
    }
  }
  if (i <= n) dispatch(base_name(w[i]), w, i + 1, n, is_ps, level, skips_hooks, piped)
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
    if (j > i && w[j - 1] ~ /^(twine|build|flit|hatch|poetry)$/) j--
    else if (base_name(w[j]) != "manage.py") j = 0
  }
  else if (prog ~ /^(npm|pnpm|yarn|bun)$/) {
    first = skip_options(w, i, n, "--filter|-F|-C|--dir|--prefix|--workspace|-w|--cwd")
    if (prog == "yarn" && w[first] == "workspace") first += 2
    if (w[first] ~ /^(exec|dlx|x)$/) j = skip_options(w, first + 1, n, "-p|--package|-c|--call")
    else if (prog != "npm" && w[first] ~ /^(prisma|cdk|cdktf|wrangler|supabase|lerna|changeset|vsce|ovsx|sst|serverless|sls)$/) j = first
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
        if (w[i + 1] ~ /(^|[^a-z])(psql|mysql|mariadb|mongosh?|redis-cli|sqlite3|dropdb|prisma|artisan|rails|manage\.py)([^a-z]|$)/) scan(w[i + 1], 0, level + 1)
        return
      }
      return
    }
    if (name ~ /^(psql|mysql|mariadb|sqlite3|cockroach|clickhouse-client|mongosh?|redis-cli|dropdb|mysqladmin|npx|prisma|php|artisan|rails|rake|bundle|python[0-9.]*|manage\.py)$/) {
      check(w, i, n, is_ps, level)
      return
    }
  }
}

function check_deletion(prog, w, i, n, is_ps, level, piped,    j, recursive, p, count_p, source) {
  recursive = has(w, i, n, "^(--recursive|-[a-zA-Z]*[rR][a-zA-Z]*)$") && prog == "rm"
  if (is_ps || prog != "rm")
    for (j = i; j <= n; j++)
      if (tolower(w[j]) ~ /^-r(e(c(u(r(s(e)?)?)?)?)?)?(:\$true)?$/ || (prog ~ /^(rd|rmdir|del|erase)$/ && tolower(w[j]) ~ /^\/+s$/)) recursive = 1
  if (recursive) check_targets(w, i, n, (is_ps || prog != "rm") ? "cmd" : "rm")

  # `find / | xargs rm` and `Get-ChildItem C:\ -Recurse | Remove-Item` take targets from the pipe.
  if (before[level] == "" || !(piped || is_ps)) return
  count_p = split(before[level], p, "\n")
  source = base_name(p[1])
  if (source == "find" && piped) check_find(p, 2, count_p)
  else if (is_ps && source ~ /^(get-childitem|gci|dir|ls|get-item|gi)$/) {
    for (j = 2; j <= count_p; j++) {
      p[j] = tolower(p[j])
      if (p[j] ~ /^-rec?u?r?s?e?$/ || p[j] == "-r") recursive = 1
      if (p[j] ~ /^-(filter|include)$/) return
    }
    if (recursive && has(p, 2, count_p, "^[^-]")) check_targets(p, 2, count_p, "rm")
    else if (recursive) report_target("ask", ".")
  }
}

function dispatch(prog, w, i, n, is_ps, level, skips_hooks, piped,    j, text) {
  if (prog ~ /^(ba|z|da|k|fi)?sh$/ || prog == "su") {
    for (j = i; j < n; j++) if (w[j] ~ /^-[a-z]*c$/) { scan(w[j + 1], 0, level + 1); return }
    if (prog == "su" || (i <= n && !has(w, i, n, "^-s$") && has(w, i, n, "^[^-]"))) return
    # No script argument: it runs what arrives on stdin.
    if (pending[level]) wants[level] = "sh"
    text = here[level]
    if (before[level] ~ /^(echo|printf)\n/) { text = before[level]; sub(/^[a-z]+\n/, "", text); gsub(/\n/, " ", text) }
    if (text != "") scan(text, 0, level + 1)
    return
  }
  if (prog == "eval") { scan(join_from(w, i, n, " "), is_ps, level + 1); return }
  if (prog ~ /^(pwsh|powershell)$/) {
    for (j = i; j < n; j++) if (tolower(w[j]) ~ /^-c(ommand)?$/) { scan(join_from(w, j + 1, n, " "), 1, level + 1); return }
    return
  }
  if (prog == "cmd") {
    for (j = i; j < n; j++) if (tolower(w[j]) ~ /^\/+[ck]$/) { scan(join_from(w, j + 1, n, " "), 1, level + 1); return }
    return
  }
  if (check_wrapper(prog, w, i, n, is_ps, level)) return

  if (prog == "git") { check_git(w, i, n, level, skips_hooks); return }
  if (prog ~ /^(rm|remove-item|ri|rd|rmdir|del|erase)$/) { check_deletion(prog, w, i, n, is_ps, level, piped); return }
  if (prog == "rimraf") { check_targets(w, i, n, "rm"); return }
  if (prog ~ /^(chmod|chown|chgrp)$/) {
    if (has(w, i, n, "^(--recursive|-[a-zA-Z]*R[a-zA-Z]*)$")) check_targets(w, i, n, "mode")
    return
  }
  if (prog == "find") {
    text = has(w, i, n, "^-delete$")
    for (j = i; j < n; j++) if (w[j] ~ /^-(exec|execdir|ok)$/ && w[j + 1] ~ /(^|\/)rm$/) text = 1
    if (text) check_find(w, i, n)
    return
  }
  if (prog ~ /^mkfs/ || prog == "wipefs" || (prog == "format" && has(w, i, n, "^[A-Za-z]:$")) || (prog == "diskutil" && has(w, i, n, "^(erase|partitionDisk|zeroDisk|secureErase)")) || (prog == "parted" && has(w, i, n, "^(mklabel|mktable|rm)$")) || (prog ~ /^(zpool|zfs)$/ && w[i] == "destroy") || prog ~ /^(format-volume|clear-disk|initialize-disk)$/) {
    flag("deny", "Formatting or wiping a disk cannot be undone. Run it yourself outside the agent if it is intended.")
    return
  }
  if (prog == "dd") {
    if (has(w, i, n, "^of=/dev/(sd|hd|nvme|vd|disk|rdisk|mmcblk)")) flag("deny", "dd onto a block device destroys the disk contents.")
    return
  }
  if (has(w, i, n, "^(--help|-help|--dry-run(=(client|server|true))?|--dryrun|--what-if)$")) return
  if (check_cloud(prog, w, i, n, is_ps, level)) return
  if (check_database(prog, w, i, n, level)) return
  check_publish(prog, w, i, n)
}

function check_cloud(prog, w, i, n, is_ps, level,    j) {
  if (prog ~ /^(terraform|tofu|terragrunt|pulumi|cdk|cdktf|sst|flyctl|fly|heroku)$/) {
    j = skip_options(w, i, n, "")
    if (w[j] ~ /^(plan|show|output)$/) return 1
    if (has(w, i, n, "^(--?destroy|destroy|apps:destroy|pg:reset)$") || (w[j] == "state" && w[j + 1] == "rm") || (w[j] == "workspace" && w[j + 1] == "delete") || (prog == "pulumi" && w[j] == "stack" && w[j + 1] == "rm"))
      flag("ask", "This destroys provisioned infrastructure or its recorded state. Review the plan output and confirm the workspace or stack.")
    return 1
  }
  if (prog ~ /^(kubectl|oc)$/) {
    j = skip_options(w, i, n, "-n|--namespace|--context|--kubeconfig|--cluster")
    if (w[j] == "exec") check_container(w, j + 1, n, is_ps, level)
    else if (w[j] == "delete" && has(w, j, n, "(^|,)(ns|namespaces?|pvc?|persistentvolumes?|persistentvolumeclaims?|crds?)(,|/|$)|^(--all|-A|--all-namespaces)$"))
      flag("ask", "This deletes a whole namespace, volume, or every matching resource. Confirm the cluster context.")
    return 1
  }
  if (prog == "helm") {
    j = skip_options(w, i, n, "-n|--namespace|--kube-context")
    if (w[j] ~ /^(uninstall|delete)$/) flag("ask", "This removes a Helm release and what it deployed. Confirm the cluster context and namespace.")
    return 1
  }
  if (prog == "aws") {
    if ((has(w, i, n, "^s3$") && (has(w, i, n, "^rb$") || (has(w, i, n, "^rm$") && has(w, i, n, "^--recursive$")))) || has(w, i, n, "^(delete-(db|table|bucket|stack|cluster|user|role|file-system|volume|snapshot|secret|repository|function|log-group|hosted-zone|cache-cluster|replication-group|backup|objects?$)|terminate-instances|schedule-key-deletion)"))
      flag("ask", "This permanently deletes cloud resources or data. Confirm the account, region, and backups.")
    return 1
  }
  if (prog ~ /^(gcloud|az|gsutil)$/) {
    if (has(w, i, n, "^delete$") || (has(w, i, n, "^rm$") && has(w, i, n, "^(-r|-R|--recursive|-a)$")) || (prog == "gsutil" && has(w, i, n, "^rb$")))
      flag("ask", "This permanently deletes cloud resources. Confirm the project or subscription.")
    return 1
  }
  if (prog == "gh") {
    i = skip_options(w, i, n, "-R|--repo")
    if (w[i] ~ /^(repo|release|secret|variable)$/ && w[skip_options(w, i + 1, n, "-R|--repo")] == "delete")
      flag("ask", "This deletes a GitHub " w[i] " for everyone. Confirm the exact target.")
    else if (w[i] == "api")
      for (; i <= n; i++) if (toupper(w[i]) ~ /^(-XDELETE|--METHOD=DELETE)$/ || (w[i] ~ /^(-X|--method)$/ && toupper(w[i + 1]) == "DELETE"))
        flag("ask", "This sends a DELETE request to the GitHub API. Confirm the exact target.")
    return 1
  }
  if (prog ~ /^(docker|podman|nerdctl|docker-compose|podman-compose)$/) {
    j = skip_options(w, i, n, "-H|--host|-c|--context|-f|--file|-p|--project-name|--profile|--env-file")
    if (w[j] == "compose") { j = skip_options(w, j + 1, n, "-f|--file|-p|--project-name|--profile|--env-file"); prog = "docker-compose" }
    if (w[j] ~ /^(exec|run)$/ || (w[j] == "container" && w[j + 1] == "exec")) { check_container(w, j + 1, n, is_ps, level); return 1 }
    if ((w[j] == "system" && w[j + 1] == "prune" && has(w, j, n, "^(-a|--all|--volumes|-af|-fa)$")) || (w[j] == "volume" && w[j + 1] ~ /^(rm|remove|prune)$/) || (prog ~ /compose$/ && w[j] == "down" && has(w, j, n, "^(-v|--volumes)$")))
      flag("ask", "This removes container volumes or all unused images; volume data is not recoverable.")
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
  if (prog ~ /^(psql|mysql|mariadb|sqlite3|sqlcmd|duckdb|cockroach|clickhouse-client|clickhouse|supabase|wrangler|turso)$/) {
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
      || (prog == "redis-cli" && tolower(text) ~ /(^| )flush(all|db)( |$)/) \
      || (prog ~ /^(mongo|mongosh)$/ && text ~ /dropDatabase\(|\.drop\(|deleteMany\( *\{ *\} *\)/)) {
    reset_database()
    return 1
  }
  return 0
}

function reset_database() {
  flag("ask", "This erases every record in the database it points to. Confirm which database that is and that a backup exists.")
}

function check_publish(prog, w, i, n,    j) {
  if (prog !~ /^(npm|pnpm|yarn|bun|cargo|poetry|uv|gem|twine|dotnet|deno|jsr|flit|hatch|changeset|lerna|vsce|ovsx)$/ || has(w, i, n, "^-n$")) return
  j = skip_options(w, i, n, "--filter|-F|-C|--dir|--prefix|--workspace|-w|--cwd|-p|--package|--manifest-path")
  if (prog == "yarn" && w[j] == "workspace") j += 2
  if (w[j] ~ /^(publish|unpublish)$/ || (prog == "gem" && w[j] ~ /^(push|yank)$/) || (prog == "twine" && w[j] == "upload") || (prog == "yarn" && w[j] == "npm" && w[j + 1] == "publish") || (prog == "dotnet" && w[j] == "nuget" && w[j + 1] == "push"))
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

function check_git(w, i, n, level, skips_hooks,    sub_cmd, everything, forced) {
  while (i <= n && w[i] ~ /^-/) {
    if (w[i] == "-c" && tolower(w[i + 1]) ~ /^core\.hookspath=/) skips_hooks = 1
    if (w[i] ~ /^(-C|-c|--git-dir|--work-tree|--namespace)$/) i++
    i++
  }
  if (i > n) return
  sub_cmd = w[i]; i++
  everything = "^(\\.|\\./|:/|\\*)$"
  forced = has(w, i, n, "^(-f|--force)$")

  if (sub_cmd == "push" && !has(w, i, n, "^(--dry-run|-n)$")) {
    if (has(w, i, n, "^(--force|-[a-zA-Z]*f[a-zA-Z]*|--mirror)$") || has(w, i, n, "^\\+"))
      flag("ask", "Force-push overwrites remote history. Prefer --force-with-lease, and confirm nobody else has pushed to this branch.")
    else if (has(w, i, n, "^--force-with-lease") && has(w, i, n, "^(main|master|HEAD:main|HEAD:master)$"))
      flag("ask", "This rewrites the history of the default branch. Confirm that is intended.")
    else if (has(w, i, n, "^(--delete|-d)$") || has(w, i, n, "^:."))
      flag("ask", "This deletes a branch or tag on the remote. Confirm the exact ref.")
  }
  else if (sub_cmd == "reset" && has(w, i, n, "^--hard$"))
    flag("ask", "git reset --hard discards uncommitted work permanently. Run git stash first, or confirm the tree is clean.")
  else if (sub_cmd == "clean" && has(w, i, n, "^(--force|-[a-zA-Z]*f[a-zA-Z]*)$") && !has(w, i, n, "^(--dry-run|-[a-zA-Z]*n[a-zA-Z]*)$"))
    flag("ask", "git clean deletes untracked files that git cannot restore. Preview with git clean -n first.")
  else if ((sub_cmd == "checkout" && (has(w, i, n, everything) || forced)) \
      || (sub_cmd == "switch" && (forced || has(w, i, n, "^--discard-changes$"))) \
      || (sub_cmd == "restore" && has(w, i, n, everything) && (!has(w, i, n, "^(--staged|-S)$") || has(w, i, n, "^(--worktree|-W)$"))))
    flag("ask", "This overwrites every uncommitted change in the working tree. Name the files, or stash first.")
  else if (sub_cmd == "rm" && has(w, i, n, everything) && has(w, i, n, "^(--force|-[a-z]*f[a-z]*)$") && !has(w, i, n, "^--cached$"))
    flag("ask", "This deletes every tracked file, including uncommitted changes. Name the files, or stash first.")
  else if (sub_cmd == "branch" && (has(w, i, n, "^-[a-zA-Z]*D") || (has(w, i, n, "^(-d|--delete)$") && forced)))
    flag("ask", "git branch -D deletes a branch even if it is unmerged. Confirm its commits exist elsewhere.")
  else if (sub_cmd == "branch" && forced)
    flag("ask", "This moves a branch and can leave its commits without a name. Note the current commit first.")
  else if (sub_cmd == "stash" && w[i] ~ /^(drop|clear)$/)
    flag("ask", "This permanently deletes stashed work. Check git stash list and git stash show -p first.")
  else if (sub_cmd ~ /^(filter-branch|filter-repo)$/ || (sub_cmd == "reflog" && w[i] == "expire") || (sub_cmd == "gc" && has(w, i, n, "^--prune=now$")))
    flag("ask", "This rewrites history or removes the objects needed to recover from a mistake. Take a mirror clone first.")
  else if (sub_cmd == "worktree" && w[i] == "remove" && forced)
    flag("ask", "Forced worktree removal deletes its uncommitted changes.")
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
