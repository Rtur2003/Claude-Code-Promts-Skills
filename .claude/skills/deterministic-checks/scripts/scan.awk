# Content checks for scan.sh. Prints "<kind><TAB><file>:<line><detail>". Load after secrets.awk.
# Never prints the credential itself, so CI logs do not leak it.

FNR == 1 {
  path = (shown != "") ? shown : FILENAME  # scan.sh sets `shown` when it pipes a converted file
  name = tolower(path)
  markdown = (name ~ /\.(md|mdx|markdown)$/)
  binary = (name ~ /\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tgz|jar|exe|dll|so|dylib|woff2?|ttf|eot|mp4|mov|mp3|wasm|sqlite|db)$/)
  code = (name ~ /\.(jsx?|tsx?|mjs|cjs|py|go|rb|rs|java|kt|cs|php|swift|c|cc|cpp|h|hpp|sh|bash|zsh)$/)
  debuggable = (name ~ /\.(jsx?|tsx?|mjs|cjs|vue|svelte|py|go|rb|rs|php)$/)
  script = (name ~ /\.(jsx?|tsx?|mjs|cjs|vue|svelte)$/)
  if (name ~ /\.min\.m?js$/) code = debuggable = script = 0  # generated: only credentials matter
  fenced = 0; conflict = 0
  utf16 = (substr($0, 1, 2) == "\377\376" || substr($0, 1, 2) == "\376\377")
  if (utf16 && !binary) print "UTF16\t" path
}

binary || utf16 { next }

{ sub(/\r$/, "") }

markdown && /^[ \t]*(```|~~~)/ { fenced = !fenced }

# "=======" alone is also a Markdown heading underline, so it only counts after "<<<<<<<".
!fenced && /^<<<<<<< / { conflict = 1; report("CONFLICT MARKERS", "") }
!fenced && /^>>>>>>> / { conflict = 0; report("CONFLICT MARKERS", "") }
!fenced && conflict && /^=======$/ { report("CONFLICT MARKERS", "") }

{
  found = find_secret($0)
  if (found != "") report("POSSIBLE CREDENTIALS", "  " found)
}

debuggable && /(^|[^A-Za-z0-9_.])(console\.(log|debug)\(|breakpoint\(\)|i?pdb\.set_trace\(\)|binding\.pry|byebug|dbg!\(|var_dump\()/ && !/^[ \t]*(\/\/|#|\*)/ {
  report("DEBUG LEFTOVERS", "  " excerpt())
}

script && /(^|[;{} \t])debugger[ \t]*(;|$)/ && !/^[ \t]*(\/\/|\*)/ {
  report("DEBUG LEFTOVERS", "  " excerpt())
}

code && /(^|[^A-Za-z0-9_])(TODO|FIXME|XXX)([: \t(]|$)/ && !is_identifier($0) && !has_ticket($0) {
  report("UNTRACKED TODO/FIXME (no ticket reference)", "  " excerpt())
}

# `const TODO = 1` and `TODO: "todo"` name something; they are not notes.
function is_identifier(line) { return line ~ /(TODO|FIXME|XXX)[ \t]*(=|:=|:[ \t]*["\047`0-9])/ }

function has_ticket(line) {
  gsub(/(UTF|SHA|AES|RSA|ISO|CRC|RFC|TLS|HTTP|ES|CP|MD)-[0-9]+/, "", line)
  return line ~ /#[0-9]+|[A-Z][A-Z]+-[0-9]+|https?:\/\//
}

function report(kind, detail) { print kind "\t" path ":" FNR detail }

function excerpt(    s) { s = $0; gsub(/^[ \t]+|\t/, " ", s); return substr(s, 1, 100) }
