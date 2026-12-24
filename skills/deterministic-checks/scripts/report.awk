# Prints the sorted findings of scan.sh as text, JSON, GitHub annotations, or SARIF 2.1.0.
# Input: "<kind><TAB>./<file>[:<line>]<TAB><detail>". Exit code: 0 = no finding, 1 = findings.
# File names and lines come from the scanned project, so nothing in them may reach a terminal or
# the GitHub runner as a command.

BEGIN { FS = "\t" }

$1 == "ALLOWED" { allowed++; next }

{
  n++
  kind[n] = $1; detail[n] = harmless($3)
  file[n] = harmless($2); sub(/^\.\//, "", file[n]); line[n] = ""
  if ($1 !~ /^(LARGE|PRIVATE FILE)/ || $2 ~ /\.env[^:\/]*:[0-9]+$/) { line[n] = $2; sub(/^.*:/, "", line[n]); sub(/:[0-9]*$/, "", file[n]) }
}

END {
  if (format == "json") as_json()
  else if (format == "github") as_github()
  else if (format == "sarif") as_sarif()
  else as_text()
  exit n > 0
}

# Control characters, also the two-byte ones, and marks that turn the reading direction become "?".
function harmless(s) {
  gsub(/[\001-\037\177]/, "?", s)
  gsub(/\302[\200-\237]|\342\200[\216\217\252-\256]|\342\201[\246-\251]/, "?", s)
  return s
}

# The runner obeys a line that starts with :: and one that holds ##[ anywhere.
function shown(s) {
  if (s ~ /^[ ]*::/) s = "./" s
  if (ENVIRON["GITHUB_ACTIONS"] == "true") gsub(/##\[/, "##\\[", s)
  return s
}

function summary() {
  return "clean: " text " files, no conflict markers, credentials, debug leftovers, untracked TODOs, or oversized files" \
    (binary > 0 ? " (" binary " binary file(s) checked for size only)" : "") (allowed ? " (" allowed " allowed by an apei-allow comment)" : "")
}

function as_text(    i, last) {
  if (!n) { print summary(); return }
  for (i = 1; i <= n; i++) {
    if (kind[i] != last) { if (i > 1) print ""; print kind[i] ":"; last = kind[i] }
    print "  " shown(file[i]) (line[i] != "" ? ":" line[i] : "") (detail[i] != "" ? "  " shown(detail[i]) : "")
  }
  if (allowed) print "\n" allowed " more allowed by an apei-allow comment"
}

# Conflict markers, credentials, and private files stop a merge. The rest is for a person to judge.
function serious(k) { return k ~ /^(CONFLICT|POSSIBLE|PRIVATE)/ }

function quote(s,    i, c, out) {
  gsub(/\\/, "\\\\", s); gsub(/"/, "\\\"", s)
  if (s ~ /[\001-\037\177]/) {
    for (i = 1; i <= length(s); i++) { c = substr(s, i, 1); out = out (c ~ /[\001-\037\177]/ ? "?" : c) }
    s = out
  }
  gsub(/##\[/, "\\u0023#[", s)
  return "\"" s "\""
}

function as_json(    i) {
  printf "{\"tool\": \"deterministic-checks\", \"files\": %d, \"allowed\": %d, \"findings\": [", text, allowed
  for (i = 1; i <= n; i++)
    printf "%s\n  {\"severity\": \"%s\", \"rule\": %s, \"path\": %s, \"line\": %s, \"message\": %s}", (i > 1 ? "," : ""), \
      serious(kind[i]) ? "HIGH" : "LOW", quote(rule_id(kind[i])), quote(file[i]), (line[i] == "" ? "null" : line[i]), quote(message(i))
  print (n ? "\n" : "") "]}"
}

function rule_id(k) { k = tolower(k); sub(/ *\(.*$/, "", k); gsub(/[^a-z]+/, "-", k); return k }

function message(i,    k) {
  k = tolower(kind[i]); sub(/todo\/fixme/, "TODO", k); sub(/ mb/, " MB", k)
  return k (detail[i] != "" ? ": " detail[i] : "")
}

function escaped(s, property) {
  gsub(/%/, "%25", s)
  if (property) { gsub(/:/, "%3A", s); gsub(/,/, "%2C", s) }
  return s
}

function as_github(    i) {
  if (!n) print summary()
  for (i = 1; i <= n; i++)
    print "::" (serious(kind[i]) ? "error" : "warning") " file=" escaped(file[i], 1) (line[i] != "" ? ",line=" line[i] : "") "::" escaped(message(i), 0)
}

function as_sarif(    i) {
  print "{\"$schema\": \"https://json.schemastore.org/sarif-2.1.0.json\", \"version\": \"2.1.0\", \"runs\": [{\"tool\": {\"driver\": {\"name\": \"deterministic-checks\"}}, \"results\": ["
  for (i = 1; i <= n; i++)
    printf "%s  {\"ruleId\": %s, \"level\": \"%s\", \"message\": {\"text\": %s}, \"locations\": [{\"physicalLocation\": {\"artifactLocation\": {\"uri\": %s}, \"region\": {\"startLine\": %s}}}]}", (i > 1 ? ",\n" : ""), \
      quote(rule_id(kind[i])), serious(kind[i]) ? "error" : "warning", quote(message(i)), quote(uri(file[i])), (line[i] == "" ? 1 : line[i])
  print (n ? "\n" : "") "]}]}"
}

function uri(s) { gsub(/%/, "%25", s); gsub(/ /, "%20", s); gsub(/#/, "%23", s); gsub(/[?]/, "%3F", s); return s }
