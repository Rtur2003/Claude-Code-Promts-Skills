# Decides whether a Read or Grep call, or a shell command such as `cat .env`, would print a file
# that exists to hold credentials. Needs json-fields.awk, shell-text.awk, and shell-scan.awk.
#
# Only names that are precise count. A .pem can be a public certificate, so it needs "key" or
# "private" in its name; .env.example and *.pub are fine.

{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  tool = field["tool_name"]
  if (tool == "Bash" || tool == "PowerShell") scan(field["tool_input.command"] "\n", tool == "PowerShell", 0)
  else {
    judge_file(field["tool_input.file_path"])
    if (field["tool_input.output_mode"] == "content") {
      judge_file(field["tool_input.path"])
      judge_glob(field["tool_input.glob"], 1)
    }
  }
}

function judge_file(path,    kind) {
  if (reported || (kind = secret_file(path)) == "") return
  reported = 1
  decide("deny", "This would print " kind " into the conversation, where it cannot be taken back. To see which names an env file sets, use cut -d= -f1 on it. To use a value, let the program load the file, or ask the user.")
}

# A pattern such as .env* or **/.env.{local,production} that picks files made for secrets. A pattern
# that also picks ordinary files (*, *.json) is a normal search. `hidden` is 1 where * matches a dot
# at the start of a name, as in Grep and rg; a shell does not do that.
function judge_glob(pattern, hidden,    n, i, p, m, k, name, normal, re) {
  if (pattern == "" || pattern ~ /^!/) return
  if (pattern !~ /[{]/) gsub(/[ ,]+/, "\n", pattern)
  n = split(braces(pattern, 0), p, "\n")
  m = split(".env .env.local .env.production id_rsa id_ed25519 .netrc .git-credentials .pgpass .vault-token private.key server.key", name, " ")
  split("index.ts README.md main.py package.json notes.txt Makefile .gitignore .env.example config.local", normal, " ")
  for (i = 1; i <= n; i++) {
    if (p[i] == "" || p[i] ~ /^!/) continue
    if (p[i] !~ /[*?]/) { judge_file(p[i]); continue }
    re = p[i]; sub(/^.*\//, "", re)
    if (re !~ /[*?]/) { judge_file(re); continue }
    if (re ~ /[^A-Za-z0-9_.*?-]/) continue
    gsub(/[.]/, "[.]", re); gsub(/[*]/, ".*", re); gsub(/[?]/, ".", re); re = "^" re "$"
    for (k = 1; k in normal; k++) if (normal[k] ~ re && normal[k] !~ /^[.]env/) break
    if (k in normal) continue
    for (k = 1; k <= m; k++) if (name[k] ~ re && (hidden || name[k] !~ /^[.]/ || re ~ /^\^\[[.]\]/)) { judge_file(name[k]); break }
  }
}

function secret_file(path,    p, name) {
  p = path
  gsub(/\\/, "/", p); p = tolower(p)
  name = p; sub(/^.*\//, "", name)
  if (name ~ /^\.env(\.(local|dev|development|prod|production|stag(e|ing)|preview|live|secrets?|vault)(\.local)?)?$|^\.envrc$|^\.dev\.vars$|^(prod|production|staging)\.env$/) return "an env file with live values"
  if (name ~ /^id_(rsa|dsa|ecdsa|ed25519)(_[a-z0-9_-]+)?$|(private|privkey|key)[^\/]*\.pem$|\.ppk$|^(server|client|tls|ssl|private|ca|domain|privkey|.*[_-]key)\.key$/ && name !~ /public|\.pub/) return "a private key"
  if (p ~ /(^|\/)\.aws\/credentials$|(^|\/)(gcloud|\.config\/gcloud)\/(application_default_credentials\.json|credentials\.db|access_tokens\.db|legacy_credentials\/)|(^|\/)\.azure\/(accesstokens\.json|msal_token_cache)|(^|\/)\.kube\/config$|(^|\/)\.docker\/config\.json$|(^|\/)\.config\/gh\/hosts\.yml$|(^|\/)\.terraform\.d\/credentials|(^|\/)\.claude\/\.credentials\.json$|^(~|\$home|\$\{home\}|\/root|\/(home|users)\/[^\/]+)\/\.npmrc$/) return "the stored login of a command-line tool"
  if (name ~ /^(\.netrc|_netrc|\.git-credentials|\.pypirc|\.pgpass|\.vault-token)$|^(gcp-|google-|firebase-)?service[-_]?account(key|-key|_key)?\.json$/) return "a stored credential"
  return ""
}

# ---------------------------------------------------------------- shell commands

function on_redirect(word) { }

function run_heredoc(kind, body, level) { }

function run_command(w, i, n, is_ps, level,    prog, j, from) {
  while (i <= n && w[i] ~ /^(sudo|env|command|\{|\}|!|then|do|else|if|while|until|time|xargs|[A-Za-z_][A-Za-z0-9_]*=.*)$/) i++
  if (i > n) return
  prog = tolower(w[i]); sub(/^.*[\/\\]/, "", prog); sub(/\.exe$/, "", prog)
  # Programs that print a file. `source .env` and `ssh -i key` use one without printing it.
  if (prog !~ /^(cat|less|more|head|tail|bat|batcat|nl|tac|rev|strings|xxd|od|hexdump|base64|grep|egrep|fgrep|rg|ag|awk|gawk|sed|cut|sort|uniq|paste|jq|yq|fold|column|type|get-content|gc|select-string|pbcopy|xclip|clip)$/) return
  if (prog ~ /^(grep|egrep|fgrep|rg|ag)$/ && has_word(w, i + 1, n, "^(-[a-zA-Z]*[qcl][a-zA-Z]*|--(quiet|count|files-with-matches))$")) return
  if (prog == "cut" && names_only(w, i + 1, n)) return
  if (prog == "sed" && has_word(w, i + 1, n, "^(-[a-zA-Z]*i.*|--in-place.*)$")) return
  from = i + 1
  if (prog ~ /^(grep|egrep|rg)$/)                                       # --include='.env*', -g .env
    for (j = from; j <= n; j++) {
      if (w[j] ~ /^--(include|i?glob)=/) judge_glob(substr(w[j], index(w[j], "=") + 1), 1)
      else if (w[j] ~ /^(-g|--include|--i?glob)$/) judge_glob(w[j + 1], 1)
    }
  if (prog ~ /^(grep|egrep|fgrep|rg|ag|awk|gawk|sed|jq|yq)$/) {        # the first word is a pattern or a program
    for (; from <= n && w[from] ~ /^-/; from++) ;
    from++
  }
  for (j = from; j <= n; j++) if (w[j] !~ /^-/) { if (w[j] ~ /[*?{]/) judge_glob(w[j], 0); else judge_file(w[j]) }
  if (in_file[level] != "") judge_file(in_file[level])
}

# cut -d= -f1 prints the names in an env file and none of the values.
function names_only(w, i, n,    text) {
  text = " " join_from(w, i, n, " ") " "
  return text ~ / (-d *=|--delimiter==) / && text ~ / (-f *1|--fields=1) /
}

function has_word(w, i, n, re) {
  for (; i <= n; i++) if (w[i] ~ re) return 1
  return 0
}
