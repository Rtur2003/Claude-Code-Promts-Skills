# State file, one record per line, append-only:
#   E <path>  a source file was edited
#   P <cmd>   a check passed          F <cmd>  a check failed
#   M <cmd>   a check ran, but the command hides its exit code
#   B <cmd>   a check went to the background, so its result is unknown
#   Q <cmd>   a check that always prints something reported success with no output at all
#   N         Claude was already told about the edits above

# Needs json-fields.awk and shell-text.awk.

BEGIN {
  # Script and target names that mean "check this project".
  name = "(test|t|tests|unit|e2e|lint|build|typecheck|type-check|check-types|types|tsc|check|ci|verify|validate)(:[a-z0-9:_-]*|-(all|unit|integration|e2e|ci|types))?"
  extra = ENVIRON["PROOF_GATE_CHECKS"]
}

{ payload = payload $0 "\n" }

END {
  parse_payload(payload)
  RS = "\n"                          # json-fields.awk reads the payload as one record; the log has lines
  windows = (field["cwd"] ~ /^[A-Za-z]:/)
  session = field["session_id"]
  if (session !~ /^[A-Za-z0-9_-]+$/) exit 0
  log_file = ENVIRON["PROOF_GATE_STATE"] "/" session ".log"

  event = field["hook_event_name"]
  if (event == "Stop") { gate(); exit 0 }

  tool = field["tool_name"]
  if (tool == "Bash" || tool == "PowerShell") {
    result = judge(field["tool_input.command"], tool == "PowerShell")
    if (result == "") exit 0
    if (event == "PostToolUseFailure") result = "F"
    else if (field["tool_input.run_in_background"] == "true" || field["tool_response.interrupted"] == "true") result = "B"
    else if (result == "P" && silent()) result = went_to_background() ? "B" : always_prints(field["tool_input.command"]) ? "Q" : "P"
    record(result, one_line(field["tool_input.command"]))
  }
  else if (event == "PostToolUse") {
    path = field["tool_input.file_path"]
    if (path == "") path = field["tool_input.notebook_path"]
    root = relative(path, ENVIRON["CLAUDE_PROJECT_DIR"])
    path = (root != "") ? root : relative(path, field["cwd"])
    if (path != "" && is_source(path)) record("E", path)
  }
}

# True when the payload says that the command printed nothing. A payload without a result says nothing.
function silent() {
  return ("tool_response.stdout" in field) && field["tool_response.stdout"] == "" && field["tool_response.stderr"] == ""
}

# Claude Code moves a command that runs for over a minute to the background, and this hook then
# sees an empty success. A silent success after a minute is therefore no result.
function went_to_background() { return field["duration_ms"] + 0 >= 60000 }

# Test runners print a summary, so silence from one means that its result was not seen. Type
# checkers and linters are silent on success, and output sent to a file is silent too.
function always_prints(command) {
  if (command ~ />|--quiet|--silent|(^| )-(q|s)( |$)/) return 0
  return command ~ /(^|[ \/;&|])(pytest|jest|vitest|mocha|unittest|rspec|phpunit|ctest|bats|go test|cargo test|forge test|dotnet test|mix test|flutter test|(npm|pnpm|yarn|bun) (run )?(test|t))( |:|$)/
}

function one_line(s) { gsub(/[\n\r\t]+/, " ; ", s); return substr(s, 1, 400) }

function record(kind, text) { print kind " " text >> log_file; close(log_file) }

# Splits a command line into simple commands. seg[k] is one command with its quotes removed
# and spaces inside quotes turned into \001; sep[k] is what follows it: | || & && or ;
function split_commands(s, is_ps, seg, sep,    i, c, k, cur, q, end, marks, m, mark, tabs, esc) {
  k = 0; cur = ""; q = ""; marks = 0; esc = is_ps ? "`" : "\\"
  s = s "\n"
  for (i = 1; i <= length(s); i++) {
    c = substr(s, i, 1)
    if (q != "'" && c == esc) { i++; if (substr(s, i, 1) != "\n") cur = cur substr(s, i, 1); continue }
    if (q != "'" && c == "$" && substr(s, i + 1, 1) == "(") { i = close_paren(s, i + 2, is_ps); cur = cur "$()"; continue }
    if (q != "") { if (c == q) q = ""; else cur = cur (c ~ /[ \t\n]/ ? "\001" : c); continue }
    if (is_ps && c == "@" && (end = here_string_end(s, i))) { i = end; cur = cur "@"; continue }
    if (c == "'" || c == "\"") { q = c; continue }
    if (c == "#" && cur ~ /(^| )$/) { end = index(substr(s, i), "\n"); i += end - 2; continue }
    if (!is_ps && substr(s, i, 2) == "<<" && substr(s, i, 3) != "<<<") {
      i = read_mark(s, i); mark[++marks] = here_mark; tabs[marks] = here_tabs
      continue
    }
    if (c == ">" || c == "<" || (c == "&" && substr(s, i + 1, 1) == ">")) {
      sub(/ ?[0-9]$/, " ", cur); cur = cur " >"
      while (substr(s, i + 1, 1) ~ /^[>&| \t]$/) i++     # keep the target attached: " >file"
      continue
    }
    if (c ~ /[ \t\r()]/) { if (cur !~ / $/) cur = cur " "; continue }
    if (c ~ /[;|&\n]/) {
      if (substr(s, i + 1, 1) == c && c ~ /[|&]/) { c = c c; i++ }
      gsub(/ +>[^ ]*/, "", cur); gsub(/^ +| +$/, "", cur)
      if (cur != "") { seg[++k] = cur; sep[k] = (c == "\n") ? ";" : c }
      cur = ""
      if (c == "\n") {
        for (m = 1; m <= marks; m++) if ((end = skip_body(s, i, mark[m], tabs[m]))) i = end
        marks = 0
      }
      continue
    }
    cur = cur c
  }
  return k
}

# "" when the command runs no check, "P" when a failing check would fail the command,
# "M" when its result is hidden.
function judge(command, is_ps,    seg, sep, n, k, found, pipefail, errexit) {
  n = split_commands(command, is_ps, seg, sep)
  found = 0; pipefail = 0; errexit = 0
  for (k = 1; k <= n; k++) {
    if (seg[k] ~ /^set .*pipefail/) pipefail = 1
    if (seg[k] ~ /^set -[a-z]*e/) errexit = 1
    if (is_check(seg[k])) {
      found = 1
      if (visible(seg, sep, k, n, pipefail, errexit)) return "P"
    }
  }
  # A project pattern may describe the whole line instead of one command in it.
  if (!found && extra != "" && one_line(command) ~ extra) return visible(seg, sep, n, n, pipefail, errexit) ? "P" : "M"
  return found ? "M" : ""
}

# `npm test | tail`, `npm test || true`, and `npm test; echo done` all exit 0 on failure.
function visible(seg, sep, k, n, pipefail, errexit) {
  for (; k <= n; k++) {
    if (sep[k] == "&") return 0
    if (k == n) return 1
    if (sep[k] == "|" && !pipefail) return 0
    if (sep[k] == "||") {
      if (seg[k + 1] ~ /^[{] /) return last_exits(seg, k + 1, n)
      return seg[k + 1] ~ /^(exit [1-9$]|false$|return [1-9])/
    }
    if (sep[k] == ";" && !errexit) return seg[k + 1] ~ /^exit \$/ || seg[k + 1] == "}"
  }
  return 1
}

# `|| { echo failed; exit 1; }` keeps the failure.
function last_exits(seg, k, n) {
  for (; k <= n; k++) if (seg[k] ~ /^([{] )?exit [1-9]/) return 1
  return 0
}

function strip_path(s,    word) {
  word = s; sub(/ .*$/, "", word)
  s = substr(s, length(word) + 1)
  gsub(/\\/, "/", word); sub(/^.*\//, "", word); word = tolower(word); sub(/\.(exe|cmd|bat|ps1)$/, "", word)
  return word s
}

# Removes what only wraps the real program: FOO=1, sudo, timeout 60, uv run, npx, ...
function unwrap(s,    old, at) {
  do {
    old = s
    sub(/^[A-Za-z_][A-Za-z0-9_]*=[^ ]* /, "", s)
    if (s != old) continue
    s = strip_path(s); old = s
    sub(/^(rtk( bypass| proxy)?|env|time|sudo|command|exec|nohup|winpty|xvfb-run|&) /, "", s)
    sub(/^timeout( -[^ ]+)* [0-9.]+[smhd]? /, "", s)
    sub(/^(uv|poetry|pipenv|pdm|hatch|rye) run( (--extra|--group|--with|--python|--env-file|--package|--project|--directory|-p) [^ ]+| --?[a-z-]+(=[^ ]*)?)* /, "", s)
    sub(/^(npx|bunx|pnpx|uvx)( (-p|--package|--with|--from|--python) [^ ]+| --?[a-z-]*(=[^ ]*)?)* /, "", s)
    sub(/^(npm|pnpm|yarn|bun) (exec|dlx|x)( --?[a-z-]*(=[^ ]*)?)* /, "", s)
    sub(/^bundle exec /, "", s)
    sub(/^(nyc|c8|coverage run|dotenv|cross-env)( (-m|--?[a-z-]+(=[^ ]*)?|[A-Z_]+=[^ ]*))* /, "", s)
    sub(/^(ba|z)?sh (-e )?/, "sh ", s)
    sub(/^(docker|podman) compose (exec|run)( (-e|-u|-w) [^ ]+| --?[A-Za-z-]+)* [A-Za-z0-9_-]+ /, "", s)
    if (s ~ /^(doppler|op|dotenv|infisical|mise|aws-vault|chamber) / && (at = index(s, " -- "))) s = substr(s, at + 4)
  } while (s != old)
  return s
}

function is_check(raw,    s, first) {
  if (extra != "" && raw ~ extra) return 1
  s = unwrap(raw)
  if (s ~ / --(version|help|init|collect-only|co|listtests|listTests|list-tests|showConfig|print-config|setup-plan)( |=|$)/ || s ~ /^[^ ]+ -[Vh]$/) return 0
  first = s; sub(/ .*$/, "", first)

  if (first ~ /^(npm|pnpm|yarn|bun)$/) {
    if (first == "npm") sub(/^npm( (-w|--workspace|--prefix|-C) [^ ]+| -[^ ]+)+ /, "npm ", s)
    else sub(/^(pnpm|yarn|bun)( (--filter|-F|-C|--dir|--cwd|workspace) [^ ]+| -[^ ]+)+ /, "pm ", s)
    if (s ~ /^npm ci( |$)/) return 0
    if (s ~ /:(watch|dev|serve|generate|gen|data|seed|setup|clean|update|fixtures)( |$)/) return 0
    if (s ~ ("^[a-z]+ ((run|run-script) )?" name "( |$)")) return 1
    sub(/^[a-z]+ (run )?/, "", s)                     # pnpm vitest, yarn jest
    first = s; sub(/ .*$/, "", first)
    if (first ~ /^(npm|pnpm|yarn|bun)$/) return 0
  }
  if (first ~ /^(vitest|jest|tsc|vue-tsc|svelte-check|eslint|oxlint|mocha|ava|markdownlint(-cli2)?|stylelint|pytest|py\.test|tox|nox|mypy|pyright|basedpyright|flake8|pylint|golangci-lint|rspec|rubocop|phpunit|pest|phpstan|psalm|ctest|bats|shellcheck|actionlint)$/)
    return s !~ /^vitest list( |$)/
  if (s ~ /^(biome (check|lint|ci)|ruff check|ty check|playwright test|cypress run|(node|bun|tsx)( [^ ]+)* --test|deno (test|check|lint))( |$)/) return 1
  if (s ~ /^(ruff format|black|prettier|gofmt|rustfmt|cargo fmt|biome format|dotnet format)( |$)/) return s ~ / (--check|-c|--verify-no-changes)( |$)/
  if (s ~ /^(python[0-9.]*|py)( -[^ m][^ ]*| -[WX] [^ ]+)* (-m (pytest|unittest|mypy|pyright|compileall|tox|nox|pylint|flake8|ruff check)|([^ ]*\/)?manage\.py (test|check))( |$)/) return 1
  if (s ~ /^(go (test|vet|build)|cargo( \+[^ ]+)? (test|t|check|c|clippy|build|b|nextest)|dotnet (test|build)|bazel (test|build)|swift (test|build)|flutter (test|analyze)|dart (test|analyze)|mix (test|compile)|rake (test|spec)|rails test|php artisan test|artisan test|composer (run )?(test|lint)|helm lint)( |$)/) return 1
  if (s ~ /^(terraform|tofu)( -[^ ]+)* (validate|plan)( |$)/) return 1
  if (s ~ /^(turbo|nx|lerna|moon)( [^ ]+)* (--?t(argets?)?=)?([^ ]*:)?(test|lint|build|typecheck|type-check|check|e2e)(:[^ ]*)?( |$)/) return 1
  if (s ~ /^(mvnw?|sbt)( [^ ]+)* ([^ ]*[:\/])?(test|testOnly|verify|package|install|compile|check|integration-test)( |$)/) return 1
  if (s ~ /^gradlew?( [^ ]+)* ([^ ]*:)?(test|check|build|assemble|lint|compile|connected)[A-Za-z]*( |$)/) return 1
  if (is_other_check(s, raw)) return 1
  if (s ~ /^xcodebuild( |$)/) return s !~ / (clean|-list|-showsdks|-version)$/
  if (s ~ /^g?make( -[^ ]+( [0-9]+)?| [A-Z_]+=[^ ]*)*$/) return 1
  if (s ~ /^(g?make|just|task)( [^ ]+)* (test|tests|check|lint|build|ci|verify|all|typecheck)([:_-][^ ]*)?( |$)/) return 1
  return 0
}

# Toolchains outside the web and Python mainstream, one line per field.
function is_other_check(s, raw) {
  # A script or program whose own name says that it checks: ./scripts/test.sh, bash ci/verify.sh
  if (s ~ /^(sh |python[0-9.]* )?([^ -][^ ]*\/)?(run[_-])?(all[_-])?(tests?|checks?|verify|lint|ci|build|validate)([_-](all|unit|integration|ci|tests?))?\.(sh|bash|py|ps1)( |$)/) return 1
  # Syntax checks and compilers
  if (s ~ /^(php -l|sh -n|node (--check|-c)|ruby -c|perl -c|luac -p|python[0-9.]* -m py_compile)( |$)/) return 1
  if (s ~ /^(gcc|g\+\+|cc|c\+\+|clang|clang\+\+|rustc|javac|kotlinc|swiftc|ghc|gfortran|nasm|erlc|arm-none-eabi-g(cc|\+\+)|avr-g(cc|\+\+))( [^ ]+)* [^ ]+\.[a-z+]+( |$)/) return 1
  # Contracts
  if (s ~ /^(forge (test|build|lint|coverage|snapshot)|hardhat (test|compile|check)|truffle test|anchor (test|build)|slither|solhint|aderyn|scarb (test|build)|snforge test|(sui|aptos) move test|ape test|brownie test)( |$)/) return 1
  # Embedded and native
  if (s ~ /^(pio|platformio) (test|check|run)( |$)/) return s !~ /(-t|--target)[ =]?(upload|clean|erase|monitor)/
  if (s ~ /^(west (build|twister)|idf\.py( -[^ ]+( [^ ]+)?)* build|arduino-cli compile|meson (test|compile)|zig (build|test|ast-check)|cppcheck|clang-tidy|run-clang-tidy)( |$)/) return s !~ / -t (clean|flash)/
  if (s ~ /^cmake( [^ ]+)* --build( |$)/) return s !~ /--target (clean|install)/
  if (s ~ /^ninja( |$)/) return s !~ / (-t [a-z]+|clean|install)( |$)/
  # Data
  if (s ~ /^(dbt (test|build|compile|parse)|sqlfluff lint|sqlmesh (test|audit|plan)|dagster definitions validate|airflow dags (test|list-import-errors)|great_expectations checkpoint run|soda scan|(jupyter nbconvert|papermill)( [^ ]+)*)( |$)/) return s !~ /^jupyter/ || s ~ / --execute/
  if (raw ~ /(^|[\/ ])Rscript .*(devtools|testthat|tinytest|rcmdcheck|lintr)::/ || raw ~ /(^|[\/ ])R CMD check( |$)/) return 1
  if (raw ~ /(^|[\/ ])julia .*Pkg\.test/) return 1
  # Games and apps
  if (s ~ /^(godot[^ ]*|redot[^ ]*)( |$)/) return s ~ / --(headless|check-only|test|run-tests)( |$)/ && s !~ / --(version|help)( |$)/
  if (raw ~ /[Uu]nity.* -runTests( |$)/) return 1
  if (s ~ /^(flutter build|swiftlint|ktlint|detekt|maestro test|detox (test|build)|expo-doctor|(next|vite|nuxt|astro|remix|webpack|rollup|tsup|esbuild|parcel|ng|expo export) ?(build|check|test|lint|typecheck)?)( |$)/) return s !~ /^(next|vite|nuxt|astro|remix|ng|parcel)( (dev|start|serve|preview|add|generate|g|new)|$)/
  # Other languages
  if (s ~ /^(gotestsum|ginkgo|staticcheck|cabal (test|build|check)|stack (test|build)|hlint|dune (test|build|runtest)|lein (test|check)|clj(ure)? -[MX]:?test|clojure -[MX]:?test|scala-cli (test|compile)|rebar3 (eunit|ct|compile|dialyzer)|gleam (test|build|check)|mix (credo|dialyzer)|elm-test|elm make|crystal spec|nim (c|check)|ant test|buck2? (test|build)|bazelisk (test|build)|wasm-pack (test|build)|cargo (llvm-cov|tarpaulin|miri|hack|deny)|tsgo|pyrefly check|behave|robot|pre-commit run|hatch test)( |$)/) return 1
  # Infrastructure and interfaces
  if (s ~ /^(tflint|tfsec|checkov|trivy config|kubeconform|kubeval|kustomize build|helm (template|test)|packer validate|ansible-lint|hadolint|yamllint|promtool (check|test)|nginx -t|buf (lint|build|breaking)|spectral lint|conftest (test|verify)|docker (build|buildx build)|docker compose (build|config)|sam (validate|build)|cdk synth|bicep build)( |$)/) return 1
  if (s ~ /^(terraform|tofu)( -[^ ]+)* fmt .*-check/ || s ~ /^ansible-playbook( [^ ]+)* --(syntax-check|check)( |$)/) return 1
  return 0
}

function normal(p) {
  gsub(/\\/, "/", p)
  if (windows && p ~ /^\/[a-zA-Z]\//) p = substr(p, 2, 1) ":" substr(p, 3)
  if (p ~ /^[A-Za-z]:/) p = tolower(p)
  return p
}

# Path relative to the project, or "" when the file is outside it.
function relative(path, root,    p, r) {
  if (path == "") return ""
  p = normal(path); r = normal(root); sub(/\/$/, "", r)
  if (p !~ /^(\/|[a-z]:)/) return p
  if (r != "" && index(p, r "/") == 1) return substr(p, length(r) + 2)
  return ""
}

function is_source(p) {
  p = tolower(p)
  if (p ~ /(^|\/)(\.git|\.claude|node_modules|dist|build)\//) return 0
  if (p ~ /(^|\/)((requirements|constraints)[^\/]*|cmakelists|conanfile)\.txt$/) return 1
  return p !~ /\.(md|mdx|markdown|txt|rst|adoc|log|csv|svg|png|jpe?g|gif|webp|ico|pdf)$/ && p !~ /(^|\/)(license|changelog|notice|authors|\.gitignore|\.env[^\/]*)$/
}

function gate(    line, kind, rest, n, i, seen, files, last, shown, why, message) {
  if (field["stop_hook_active"] == "true") exit 0
  n = 0; last = ""
  while ((getline line < log_file) > 0) {
    kind = substr(line, 1, 1); rest = substr(line, 3)
    if (kind == "E") { if (!(rest in seen)) { seen[rest] = 1; files[++n] = rest } }
    else if (kind == "P" || kind == "N") { for (i in seen) delete seen[i]; n = 0; last = "" }
    else last = kind
  }
  close(log_file)
  if (n == 0) exit 0

  if (admits(field["last_assistant_message"])) { record("N", ""); exit 0 }

  shown = ""
  for (i = 1; i <= n && i <= 5; i++) shown = shown (i > 1 ? ", " : "") files[i]
  if (n > 5) shown = shown " and " (n - 5) " more"
  gsub(/["\\]/, "?", shown); gsub(/[^ -~]/, "?", shown)

  why = "no test, build, lint, or type check has run since"
  if (last == "F") why = "the last check after that failed"
  if (last == "M") why = "the last check hid its exit code (a pipe, `|| true`, or a trailing command), so its result proves nothing"

  if (last == "B") why = "the last check ran in the background or was cut off, so its result is not known here"
  if (last == "Q") why = "the last check printed nothing, although that runner always prints a summary, so its result was not seen"

  record("N", "")
  printf "{\"decision\":\"block\",\"reason\":\"%s changed, and %s. Run the check that covers this change with its exit code visible, fix what it reports, then finish. If no check applies or it cannot run here, finish by stating, with the first two words in English: Not verified: <what and why>.\"}\n", shown, why
}

# True when the message says openly that something was not checked. The marker the gate asks for
# counts in any language around it. Free wording counts in English only, and a sentence such as
# "nothing is left unverified" claims the opposite.
function admits(message,    n, i, part) {
  message = tolower(message)
  gsub(/\342\200\231/, "'", message)
  gsub(/[*_`]/, "", message)
  if (message ~ /(^|[^a-z])not verified *:/) return 1
  n = split(message, part, /[.!?\n;]+/)
  for (i = 1; i <= n; i++) {
    if (part[i] ~ /(^|[^a-z])(no|nothing|none|zero|never|neither|isn't anything|not a single)([^a-z].*)?[^a-z](untested|unverified|not (been )?(tested|verified|checked)|left (to (test|verify)))/) continue
    gsub(/previously (untested|unverified|not tested)|run into/, "", part[i])
    if (part[i] ~ /not (been )?(verified|tested)|(^|[^a-z])(unverified|untested)([^a-z]|$)|no (tests?|checks?) (was|were|have been|has been|could be) run|no (automated )?(tests?|checks?) (covers?|exists?|exercises?)|(tests?|checks?|suite|build|it|this) (was|were|is|are|has|have)( not|n't)( yet)?( been)? (run|executed|verified|tested|checked)|without (running|having run)[a-z ]* (tests?|checks?|suite)|(did not|didn't|have not|haven't|was not|wasn't|could not|couldn't|cannot|can't)( yet| been)?( able to)? (run|verify|verified|test)/) return 1
  }
  return 0
}
