# Judges one Write, Edit, NotebookEdit, Bash, or PowerShell call. Prints nothing when it is
# fine, otherwise the decision. When the target is a file made for secrets, such as .env, the
# line "@private <path>" comes first: the shell script then asks git once whether it is ignored.
#
# Needs json-fields.awk, secrets.awk, shell-text.awk, and shell-scan.awk.

{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  tool = field["tool_name"]
  if (tool == "Bash" || tool == "PowerShell") {
    scan(field["tool_input.command"] "\n", tool == "PowerShell", 0)
    exit 0
  }
  target = field["tool_input.file_path"]
  if (target == "") target = field["tool_input.notebook_path"]
  text = field["tool_input.content"] "\n" field["tool_input.new_string"] "\n" field["tool_input.new_source"]
  # A key that the edit only carries along was in the file before; blank it and look for others.
  while ((found = find_secret(text)) != "" && index(field["tool_input.old_string"], secret_value)) {
    at = index(text, secret_value)
    text = substr(text, 1, at - 1) " " substr(text, at + length(secret_value))
  }
  if (found != "") refuse(found, target)
}

function refuse(found, target,    name) {
  if (reported++) return
  gsub(/\\/, "/", target)
  name = tolower(target); sub(/^.*\//, "", name)
  if (target !~ /\n/ && name ~ /^(\.env(\..+)?|.+\.env|\.envrc|\.dev\.vars|\.secrets|\.netrc|\.pypirc|\.npmrc|\.git-credentials|credentials|.+\.tfvars|\.(ba|z)shrc|\.(bash_|z)?profile|\.zshenv)$/ && name !~ /example|sample|template|\.dist$/) {
    if (target !~ /^(\/|[A-Za-z]:|~)/) target = field["cwd"] "/" target
    gsub(/\\/, "/", target)
    print "@private " target
    decide("deny", "This would put what looks like a live credential (" found ") into a file that git does not ignore. Add the file to .gitignore first, then write it again.")
    return
  }
  decide("deny", "This write contains what looks like a live credential: " found ". Reference an environment variable or secret manager instead. If it is a documentation placeholder, make that obvious, for example by including EXAMPLE in it.")
}

# ---------------------------------------------------------------- shell commands
# Only commands that put literal text into a file count: echo, printf, cat with a heredoc, tee,
# sed -i, and Set-Content. A key that a command only uses, as in a curl header, is not written.

function on_redirect(word) { }

function run_command(w, i, n, is_ps, level,    prog, text, target, j) {
  while (i <= n && w[i] ~ /^(sudo|env|command|\{|then|do|else|[A-Za-z_][A-Za-z0-9_]*=.*)$/) i++
  if (i > n) return
  prog = tolower(w[i]); sub(/^.*\//, "", prog)
  target = out_file[level]
  if (prog ~ /^(tee|set-content|add-content|out-file)$/) {
    for (j = i + 1; j <= n; j++) if (w[j] !~ /^-/) { target = w[j]; break }
    text = join_from(w, j + 1, n, "\n") "\n" before[level] "\n" here[level]
  }
  else if (prog ~ /^(echo|printf|write-output)$/) text = join_from(w, i + 1, n, " ")
  else if (prog == "cat") text = here[level]
  else if (prog == "sed" && has_word(w, i, n, "^(-[a-zA-Z]*i.*|--in-place.*)$")) { text = join_from(w, i + 1, n - 1, "\n"); target = w[n] }
  else return
  if (target == "" || target ~ /^\/dev\//) return
  if (pending[level]) { wants[level] = "file"; body_target[level] = target }
  if (text != "") written(text, target)
}

function run_heredoc(kind, body, level) { written(body, body_target[level]) }

function written(text, target,    found) {
  if ((found = find_secret(text)) != "") refuse(found, target)
}

function has_word(w, i, n, re) {
  for (; i <= n; i++) if (w[i] ~ re) return 1
  return 0
}
