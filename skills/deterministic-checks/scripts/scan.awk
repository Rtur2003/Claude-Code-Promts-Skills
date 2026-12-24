# Content checks for scan.sh. Prints "<kind><TAB><file>:<line><TAB><detail>". Load after secrets.awk.
# Never prints the credential itself, so CI logs do not leak it.

FNR == 1 {
  path = (shown != "") ? shown : FILENAME  # scan.sh sets `shown` when it pipes a converted file
  name = tolower(path)
  printed = path; gsub(/[\t\n\r]/, "?", printed)
  markdown = (name ~ /\.(md|mdx|markdown)$/)
  binary = (name ~ /\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tgz|jar|exe|dll|so|dylib|woff2?|ttf|eot|mp4|mov|mp3|wasm|sqlite|db)$/)
  code = (name ~ /\.(jsx?|tsx?|mjs|cjs|py|go|rb|rs|java|kt|cs|php|swift|c|cc|cpp|h|hpp|sh|bash|zsh)$/)
  debuggable = (name ~ /\.(jsx?|tsx?|mjs|cjs|vue|svelte|py|go|rb|rs|php)$/)
  script = (name ~ /\.(jsx?|tsx?|mjs|cjs|vue|svelte)$/)
  hashes = (name ~ /\.(py|rb|sh|bash|zsh|php)$/)            # languages where # starts a comment
  # A program whose job is to print: a command-line tool, a build script, an example.
  prints = ($0 ~ /^#!/ || name ~ /(^|\/)(bin|cli|cmd|scripts?|tools?|examples?|benchmarks?)\/|(^|\/)(cli|build|gulpfile|gruntfile)\.[a-z]+$|\.config\.[a-z]+$/)
  folders = split(ENVIRON["cli_folders"], folder, "\n")
  for (i = 1; i <= folders; i++) if (folder[i] != "" && index(path, folder[i]) == 1) prints = 1
  logs = 0
  if (name ~ /\.min\.m?js$/) code = debuggable = script = 0  # generated: only credentials matter
  public_google = (name ~ /google-?service(s|-info)\.(json|plist)$/)
  env_file = (in_git && !index("\n" ENVIRON["ignored_files"] "\n", "\n" substr(path, index(path, "./") == 1 ? 3 : 1) "\n") && name ~ /(^|\/)\.env(\.(local|dev|development|prod|production|staging))?$/); env_reported = 0
  fenced = 0; conflict = 0; inside = ""; previous = ""; key_line = 0
  utf16 = (substr($0, 1, 2) == "\377\376" || substr($0, 1, 2) == "\376\377")
  if (utf16 && !binary) print "UTF16\t" path
}

binary || utf16 { next }

{ sub(/\r$/, "") }

{ allow = ($0 ~ /apei-allow: *[^ ]/ || previous ~ /^[ \t]*(\/\/|#|\/\*|--|<!--).*apei-allow: *[^ ]/); previous = $0 }

markdown && /^[ \t]*(```|~~~)/ { fenced = !fenced }

# "=======" alone is also a Markdown heading underline, so it only counts after "<<<<<<<".
!fenced && /^<<<<<<< / { conflict = 1; report("CONFLICT MARKERS", "") }
!fenced && /^>>>>>>> / { conflict = 0; report("CONFLICT MARKERS", "") }
!fenced && conflict && /^=======$/ { report("CONFLICT MARKERS", "") }

{
  # A key block needs its body: a header above "..." is a template.
  if (key_line) {
    if (match($0, /[A-Za-z0-9+\/]+/) && RLENGTH >= 40 && !is_placeholder($0)) { report("POSSIBLE CREDENTIALS", "private key", key_line); key_line = 0 }
    else if (FNR - key_line > 4) key_line = 0
  }
  found = find_secret($0)
  if (found == "private key" && secret_value ~ /-----$/) key_line = FNR
  else if (found != "") report("POSSIBLE CREDENTIALS", found)
}

# An env file that git will take. A committed .env with public defaults is a normal pattern in
# some frameworks, so a value under a name such as API_KEY or PASSWORD has to be filled in.
env_file && !env_reported && /^[ \t]*(export +)?[A-Za-z0-9_]*(SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|API_KEY|ACCESS_KEY)[A-Za-z0-9_]*=./ {
  value = $0; sub(/^[^=]*=[ \t"\047]*/, "", value); sub(/["\047 \t].*$/, "", value)
  if (length(value) >= 6 && !is_placeholder(value) && tolower(value) !~ /^(secret|password|postgres|root|admin|null|none|true|false|local|test|dev|\$|<)/) {
    env_reported = 1
    report("PRIVATE FILE NOT IGNORED BY GIT", "an env file with filled-in secrets")
  }
}

# Code and comments are told apart only in files where one of the last checks can apply.
!code && !debuggable { next }

inside == "" && !/\/\*|`|"""|\047\047\047|TODO|FIXME|XXX|console\.|breakpoint|set_trace|binding\.pry|byebug|dbg!|var_dump|debugger/ { next }

{
  split_line($0)

  if (debuggable && plain ~ /(^|[^A-Za-z0-9_.])(breakpoint\(\)|i?pdb\.set_trace\(\)|binding\.pry|byebug|dbg!\(|var_dump\()/)
    report("DEBUG LEFTOVERS", excerpt())
  # After three in one file, printing is probably what the file is for: say it once.
  if (debuggable && !prints && plain ~ /(^|[^A-Za-z0-9_.])console\.(log|debug)\(/ && !/eslint-disable(-line)?[^a-z].*no-console/ && ++logs <= 4)
    report("DEBUG LEFTOVERS", logs < 4 ? excerpt() : "more console.log lines follow in this file, so it may print on purpose")
  if (script && plain ~ /(^|[;{} \t])debugger[ \t]*(;|$)/) report("DEBUG LEFTOVERS", excerpt())
  if (code && commented ~ /^[ \t*!-]*(TODO|FIXME|XXX)([: \t(]|$)|(^|[^A-Za-z0-9_])(TODO|FIXME|XXX)(\([^)]*\))?:/ && !has_ticket($0))
    report("UNTRACKED TODO/FIXME (no ticket reference)", excerpt())
}

# Sets `plain` to the code of a line and `commented` to its comments, both without the text
# inside strings and docstrings. `inside` carries a block comment, a template literal, or a Python docstring
# over to the next line. It is a reader for ordinary code, not a parser: a quote inside a
# regular expression literal can hide the rest of that line.
function split_line(s,    i, c, two, three, n) {
  plain = ""; commented = ""
  n = length(s)
  for (i = 1; i <= n; i++) {
    c = substr(s, i, 1); two = substr(s, i, 2); three = substr(s, i, 3)
    if (inside == "*/") { if (two == "*/") { inside = ""; i++ } else commented = commented c; continue }
    if (inside == "\"\"\"" || inside == "\047\047\047") { if (three == inside) { inside = ""; i += 2 } continue }
    if (inside != "") {
      if (c == "\\") i++
      else if (c == inside) inside = ""
      continue
    }
    if (hashes ? (c == "#" && (i == 1 || substr(s, i - 1, 1) ~ /[ \t;]/)) : 0) { commented = commented substr(s, i + 1); break }
    if (!hashes || name ~ /\.php$/) {
      if (two == "//" && substr(s, i - 1, 1) != ":") { commented = commented substr(s, i + 2); break }
      if (two == "/*") { inside = "*/"; i++; continue }
    }
    if (name ~ /\.py$/ && (three == "\"\"\"" || three == "\047\047\047")) { inside = three; i += 2; continue }
    if (c == "\"" || (c == "\047" && name !~ /\.rs$/) || (c == "`" && (script || name ~ /\.go$/))) { inside = c; plain = plain c; continue }
    plain = plain c
  }
  if (inside == "\"" || inside == "\047") inside = ""          # an ordinary string ends with its line
}

function has_ticket(line) {
  gsub(/(UTF|SHA|AES|RSA|ISO|CRC|RFC|TLS|HTTP|ES|CP|MD)-[0-9]+/, "", line)
  return line ~ /#[0-9]+|[A-Z][A-Z]+-[0-9]+|https?:\/\//
}

function report(kind, detail, at) {
  if (!at) at = FNR
  print (allow ? "ALLOWED" : kind) "\t" printed ":" at "\t" (allow ? kind : detail)
}

function excerpt(    s) { if (found != "") return "(the line holds a credential, so it is not shown)"; s = $0; sub(/^[ \t]+/, "", s); gsub(/\t/, " ", s); if (length(s) > 100) { s = substr(s, 1, 100); sub(/[\300-\377][\200-\277]*$/, "", s) } return s }
