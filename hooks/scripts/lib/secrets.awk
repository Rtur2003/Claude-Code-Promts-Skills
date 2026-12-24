# Finds live-looking credentials. find_secret(text) returns a label, or "" if none, and
# puts the value it found in `secret_value`. Never print that value.
#
# Three kinds of evidence, in this order:
#   1. A fixed format: a private key block, or a prefix that only one vendor uses.
#   2. A structure: a password in a connection string, a Supabase service_role JWT, a bot token.
#   3. A name such as *_SECRET, *_KEY, or *_TOKEN with a long random literal as its value.
# Placeholders, local defaults, and values that read like words are left alone.
#
# No regex intervals and no gawk functions: macOS awk and mawk 1.3.4 lack them. The time is
# linear in the size of the text: nothing copies the rest of the text once per match.
# This file is identical in hooks/scripts/lib/ and the deterministic-checks skill
# (tests/test_repo_consistency.py enforces it), so each can be copied on its own.

# A rule is: label, literal prefix, allowed characters after it, minimum length after it.
function add_rule(label, prefix, chars, min,    escaped) {
  rules++
  rule_label[rules] = label; rule_prefix[rules] = prefix
  rule_chars[rules] = "^[" chars "]+"; rule_min[rules] = min
  escaped = prefix
  gsub(/[.]/, "[.]", escaped)
  rule_split[rules] = escaped
}

function load_rules(    alnum, word, hex, base64) {
  alnum = "A-Za-z0-9"; word = "A-Za-z0-9_-"; hex = "a-f0-9"; base64 = "A-Za-z0-9+/="
  # Clouds and hosting
  add_rule("AWS access key", "AKIA", "A-Z0-9", 16)
  add_rule("AWS temporary key", "ASIA", "A-Z0-9", 16)
  add_rule("Google API key", "AIza", word, 35)
  add_rule("Google OAuth client secret", "GOCSPX-", word, 24)
  add_rule("Azure storage key", "AccountKey=", base64, 80)
  add_rule("DigitalOcean token", "dop_v1_", hex, 64)
  add_rule("DigitalOcean token", "doo_v1_", hex, 64)
  add_rule("DigitalOcean token", "dor_v1_", hex, 64)
  add_rule("Cloudflare user token", "cfut_", alnum, 40)
  add_rule("Cloudflare account token", "cfat_", alnum, 40)
  add_rule("Cloudflare global key", "cfk_", alnum, 40)
  add_rule("Vercel token", "vcp_", alnum, 24)
  add_rule("Vercel integration token", "vci_", alnum, 24)
  add_rule("Vercel app token", "vca_", alnum, 24)
  add_rule("Vercel refresh token", "vcr_", alnum, 24)
  add_rule("Vercel API key", "vck_", alnum, 24)
  add_rule("Fly.io token", "fm2_", base64, 100)
  add_rule("Heroku key", "HRKU-", word, 36)
  add_rule("Pulumi token", "pul-", hex, 40)
  add_rule("Tailscale key", "tskey-", word, 24)
  # Models
  add_rule("Anthropic API key", "sk-ant-", word, 24)
  add_rule("OpenAI project key", "sk-proj-", word, 24)
  add_rule("OpenAI service key", "sk-svcacct-", word, 24)
  add_rule("OpenAI admin key", "sk-admin-", word, 24)
  add_rule("OpenRouter key", "sk-or-v1-", word, 24)
  add_rule("API key (sk-)", "sk-", alnum, 20)
  add_rule("Groq key", "gsk_", alnum, 40)
  add_rule("xAI key", "xai-", alnum, 60)
  add_rule("Hugging Face token", "hf_", alnum, 34)
  add_rule("Perplexity key", "pplx-", alnum, 40)
  add_rule("Replicate token", "r8_", alnum, 37)
  add_rule("LangSmith key", "lsv2_pt_", "a-f0-9_", 40)
  add_rule("LangSmith key", "lsv2_sk_", "a-f0-9_", 40)
  add_rule("Pinecone key", "pcsk_", "A-Za-z0-9_", 40)
  # Code, packages, and builds
  add_rule("GitHub token", "ghp_", alnum, 36)
  add_rule("GitHub token", "gho_", alnum, 36)
  add_rule("GitHub token", "ghu_", alnum, 36)
  add_rule("GitHub token", "ghs_", alnum, 36)
  add_rule("GitHub token", "ghr_", alnum, 36)
  add_rule("GitHub fine-grained token", "github_pat_", "A-Za-z0-9_", 60)
  add_rule("GitLab token", "glpat-", "A-Za-z0-9_.-", 20)
  add_rule("GitLab deploy token", "gldt-", word, 20)
  add_rule("GitLab runner token", "glrt-", "A-Za-z0-9_.-", 20)
  add_rule("GitLab trigger token", "glptt-", word, 20)
  add_rule("GitLab job token", "glcbt-", word, 20)
  add_rule("GitLab application secret", "gloas-", word, 20)
  add_rule("GitLab agent token", "glagent-", word, 20)
  add_rule("GitLab SCIM token", "glsoat-", word, 20)
  add_rule("npm token", "npm_", alnum, 36)
  add_rule("PyPI token", "pypi-AgEI", word, 50)
  add_rule("RubyGems key", "rubygems_", hex, 48)
  add_rule("Docker token", "dckr_pat_", word, 24)
  add_rule("Docker organization token", "dckr_oat_", word, 24)
  # Data
  add_rule("Supabase secret key", "sb_secret_", word, 24)
  add_rule("Supabase access token", "sbp_", hex, 40)
  add_rule("Neon key", "napi_", alnum, 60)
  add_rule("PlanetScale password", "pscale_pw_", word, 32)
  add_rule("PlanetScale token", "pscale_tkn_", word, 32)
  add_rule("PlanetScale token", "pscale_oauth_", word, 32)
  add_rule("Databricks token", "dapi", hex, 32)
  # Secrets, logs, and work tools
  add_rule("Vault token", "hvs.", word, 24)
  add_rule("Vault token", "hvb.", word, 24)
  add_rule("Doppler token", "dp.pt.", alnum, 40)
  add_rule("Doppler token", "dp.ct.", alnum, 40)
  add_rule("Doppler token", "dp.sa.", alnum, 40)
  add_rule("Doppler token", "dp.st.", "A-Za-z0-9_.-", 40)
  add_rule("age secret key", "AGE-SECRET-KEY-1", "0-9A-Z", 58)
  add_rule("Sentry token", "sntryu_", hex, 64)
  add_rule("Sentry token", "sntrys_", "A-Za-z0-9+/=_", 60)
  add_rule("Sentry token", "sntrym_", "A-Za-z0-9+/=_", 60)
  add_rule("Grafana token", "glsa_", "A-Za-z0-9_", 40)
  add_rule("New Relic key", "NRAK-", "A-Z0-9", 27)
  add_rule("Postman key", "PMAK-", "a-f0-9-", 50)
  add_rule("Linear key", "lin_api_", alnum, 32)
  add_rule("Notion token", "ntn_", alnum, 40)
  add_rule("Figma token", "figd_", word, 36)
  add_rule("Atlassian token", "ATATT3", "A-Za-z0-9_=-", 100)
  add_rule("Atlassian token", "ATCTT3", "A-Za-z0-9_=-", 100)
  # Payments and messages
  add_rule("Stripe live secret key", "sk_live_", alnum, 20)
  add_rule("Stripe live restricted key", "rk_live_", alnum, 20)
  add_rule("Webhook signing secret", "whsec_", base64, 24)
  add_rule("Shopify token", "shpat_", "a-fA-F0-9", 32)
  add_rule("Shopify token", "shpca_", "a-fA-F0-9", 32)
  add_rule("Shopify token", "shppa_", "a-fA-F0-9", 32)
  add_rule("Shopify secret", "shpss_", "a-fA-F0-9", 32)
  add_rule("Square token", "sq0atp-", word, 22)
  add_rule("Square secret", "sq0csp-", word, 40)
  add_rule("Slack token", "xoxb-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxp-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxa-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxs-", "A-Za-z0-9-", 20)
  add_rule("Slack app token", "xapp-", "A-Za-z0-9-", 20)
  add_rule("Slack webhook URL", "hooks.slack.com/services/T", "A-Za-z0-9/", 36)
  add_rule("Discord webhook URL", "discord.com/api/webhooks/", "A-Za-z0-9/_-", 70)
  add_rule("Discord webhook URL", "discordapp.com/api/webhooks/", "A-Za-z0-9/_-", 70)
  add_rule("SendGrid key", "SG.", "A-Za-z0-9_.-", 60)
  add_rule("Brevo key", "xkeysib-", "A-Za-z0-9-", 64)
  add_rule("Mapbox secret token", "sk.eyJ", "A-Za-z0-9_.-", 60)
}

# ---------------------------------------------------------------- is this value real?

# Documented placeholders and obvious fillers are not credentials.
function is_placeholder(s) {
  s = tolower(s)
  return s ~ /example|placeholder|redacted|your[-_]|xxxxxx|000000|11111111|aaaaaaaa|(^|[^0-9])12345678|01234567|abcdefgh|abc123|a1b2c3|abcd1234|deadbeef|synthetic|test[-_]?(token|key|secret)|dghlihnhbxbszsbub25jz|iosfodnn|^6leixact|^mdeymzq1|^phjlcgxhy|^phlvdxi|changeme|change[-_]me|replace|dummy|notreal|not[-_]a[-_]real|fake|sample|insert[-_]|[*][*][*]|[.][.][.]/ \
    || s ~ /devstoreaccount1|eby8vdm02xnocqflquwjpl|c2y6ydjf5.r/      # published keys of the Azure emulators
}

# `distinct` = number of different characters. `variety` = how many characters it would take if
# all were equally common: about 17 for 24 random letters and digits, 1 for "aaaa". It is the
# entropy test without log(), which some builds of busybox awk do not have.
function measure(s,    i, c, seen, n, sum) {
  distinct = 0; sum = 0
  n = length(s)
  for (i = 1; i <= n; i++) { c = substr(s, i, 1); if (!(c in seen)) distinct++; seen[c]++ }
  for (c in seen) sum += (seen[c] / n) * (seen[c] / n)
  variety = 1 / sum
}

# Share of the value made of plain lower-case or Capitalized words between separators.
function wordiness(s,    n, i, p, letters) {
  n = split(s, p, /[-_.\/+=0-9]+/)
  letters = 0
  for (i = 1; i <= n; i++) if (length(p[i]) >= 3 && p[i] ~ /^[A-Z]?[a-z]+$|^[A-Z]+$/) letters += length(p[i])
  return letters / length(s)
}

# For a value behind a vendor prefix: enough different characters, and not made of words.
function looks_issued(s) {
  if (is_placeholder(s)) return 0
  measure(s)
  return distinct >= 8 && !(s ~ /[-_]/ && wordiness(s) > 0.5)
}

# For a value that only its name makes suspicious the bar is higher.
function looks_random(s,    digits) {
  if (is_placeholder(s)) return 0
  if (s ~ /^[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+$/) return 0      # a UUID is an identifier
  digits = s; gsub(/[^0-9]/, "", digits)
  if (length(digits) < 2 || digits == s) return 0
  measure(s)
  if (s ~ /^(0x)?[0-9a-f]+$|^(0x)?[0-9A-F]+$/) return length(s) >= 32 && variety >= 7
  if (s !~ /[a-z]/ || s !~ /[A-Z]/) return length(s) >= 32 && variety >= 13 && wordiness(s) < 0.3
  return variety >= 12 && wordiness(s) < 0.35
}

# ---------------------------------------------------------------- the checks

# A private key needs key material after its header, so code that only looks for the header
# is left alone. A header that ends the text counts: a line-by-line scan sees no more.
function private_key(text,    n, i, piece, header, rest) {
  n = split(text, piece, "-----BEGIN ")
  for (i = 2; i <= n; i++) {
    if (!match(piece[i], /^[A-Z ]*PRIVATE KEY( BLOCK)?-----/)) continue
    header = "-----BEGIN " substr(piece[i], 1, RLENGTH)
    rest = substr(piece[i], RLENGTH + 1, 400)
    if (rest ~ /^[ \t\r\n]*$/) { secret_value = header; return 1 }
    while (match(rest, /[A-Za-z0-9+\/]+/)) {
      if (RLENGTH >= 40 && !is_placeholder(substr(rest, RSTART, RLENGTH))) {
        secret_value = substr(rest, RSTART, RLENGTH)
        return 1
      }
      rest = substr(rest, RSTART + RLENGTH)
    }
  }
  return 0
}

function prefixed(text,    r, n, i, piece, before, last, value, prefix) {
  for (r = 1; r <= rules; r++) {
    prefix = rule_prefix[r]
    if (index(text, prefix) == 0) continue
    # Firebase configuration ships this key inside every page and app on purpose. A caller that
    # reads line by line sets public_google for google-services.json and its iOS counterpart.
    if (prefix == "AIza" && (public_google || text ~ /authDomain|mobilesdk_app_id|GOOGLE_APP_ID/)) continue
    n = split(text, piece, rule_split[r])
    last = substr(prefix, length(prefix), 1)
    for (i = 2; i <= n; i++) {
      before = substr(piece[i - 1], length(piece[i - 1]))
      if (piece[i - 1] == "" && i > 2) before = last
      if (piece[i - 1] ~ /\\[nrt]$/) before = " "                     # "\nKEY" in source code
      if (before ~ /[A-Za-z0-9_-]/) continue
      value = substr(piece[i], 1, 600)
      if (!match(value, rule_chars[r]) || RLENGTH < rule_min[r]) continue
      value = substr(value, 1, RLENGTH)
      # Words such as a CSS class have no digit; these random keys practically always do.
      if (value !~ /[0-9]/ || !looks_issued(value) || is_placeholder(prefix value)) continue
      secret_value = value
      return rule_label[r]
    }
  }
  return ""
}

# scheme://user:password@host, unless it is a local service or a documentation password.
function url_password(text,    n, i, piece, scheme, user, pass, host, at, plain) {
  n = split(text, piece, "://")
  for (i = 2; i <= n; i++) {
    scheme = tolower(substr(piece[i - 1], length(piece[i - 1]) - 39))       # postgresql+psycopg_async
    if (scheme !~ /(^|[^a-z])((postgres(ql)?|mysql|mariadb|mongodb|mssql|sqlserver|oracle|cockroachdb|redshift|snowflake|clickhouse(db)?|trino|neo4j|bolt)([+][a-z0-9_]+)?|rediss?|valkeys?|amqps?|libsql|nats|smtps?|ldaps?|s?ftp|https?)$/) continue
    if (!match(substr(piece[i], 1, 300), /^[^\/ \t\r\n"'`<>?#]*@[A-Za-z0-9_.\[-]+/)) continue
    host = substr(piece[i], 1, RLENGTH)
    match(host, /@[^@]*$/)
    user = substr(host, 1, RSTART - 1); host = tolower(substr(host, RSTART + 1))
    at = index(user, ":")
    if (!at) continue
    pass = substr(user, at + 1); user = substr(user, 1, at - 1)
    if (host ~ /^(localhost|127\.|0\.0\.0\.0|\[|host\.docker\.)|(^|\.)example(\.|$)|\.(test|localhost|invalid)$/) continue
    # A host that only a private network knows is still a real one, but there the usual value is a
    # default such as app:app1234@db. Only a password that was clearly generated counts.
    if ((host !~ /\./ || host ~ /^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)|\.(local|internal|svc|lan|intranet|corp)$/) && !generated(pass)) continue
    if (length(pass) < 8 || pass ~ /[${}%<>\[(*]/ || tolower(pass) == tolower(user) || is_placeholder(pass)) continue
    plain = tolower(pass)
    gsub(/0/, "o", plain); gsub(/[3]/, "e", plain); gsub(/[4@]/, "a", plain); gsub(/[1!]/, "i", plain); gsub(/5/, "s", plain)
    gsub(/[^a-z]/, "", plain)
    if (plain ~ /passw|^pass|secret|token|admin|^test|^my|^dev|postgres|string|^user|hunter|qwerty|letmein|apikey/) continue
    if (pass !~ /[0-9]/ || pass !~ /[A-Za-z]/) continue
    secret_value = pass
    return 1
  }
  return 0
}

# A password that nobody typed: 12 or more mixed characters, hardly one twice, no words in it.
function generated(s,    rest, words) {
  if (length(s) < 12 || s !~ /[0-9]/ || s !~ /[a-z]/ || s !~ /[A-Z]/) return 0
  rest = s; words = 0
  while (match(rest, /[A-Z]?[a-z][a-z][a-z]+/)) { words += RLENGTH; rest = substr(rest, RSTART + RLENGTH) }
  measure(s)
  return variety >= 8.5 && words < length(s) / 2
}

# Tokens whose shape shows only as a whole.
function structured(text,    n, i, piece, value, id) {
  if (index(text, "eyJ")) {
    n = split(text, piece, "eyJ")
    for (i = 3; i <= n; i++)                                        # header . payload . signature
      if (piece[i - 1] ~ /^[A-Za-z0-9_-]+\.$/ && match(piece[i], /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/)) {
        value = substr(piece[i], 1, RLENGTH)
        if (value ~ /c2VydmljZV9yb2xl|NlcnZpY2Vfcm9sZ|zZXJ2aWNlX3JvbG/ && value !~ /c3VwYWJhc2UtZGVtb|N1cGFiYXNlLWRlbW|zdXBhYmFzZS1kZW1v/) {
          secret_value = "eyJ" value
          return "Supabase service_role key"
        }
      }
  }
  if (index(text, ":AA")) {
    n = split(text, piece, ":AA")
    for (i = 2; i <= n; i++) {
      id = substr(piece[i - 1], length(piece[i - 1]) - 10)
      if (!match(id, /[0-9]+$/) || RLENGTH < 8 || RLENGTH > 10) continue
      id = substr(id, RSTART)
      if (id == "110201543" || !match(substr(piece[i], 1, 60), /^[A-Za-z0-9_-]+/) || RLENGTH != 33) continue
      value = substr(piece[i], 1, 33)
      if (looks_issued(value)) { secret_value = id ":AA" value; return "Telegram bot token" }
    }
  }
  if (index(text, "Q~")) {
    n = split(text, piece, "Q~")
    for (i = 2; i <= n; i++)
      if (substr(piece[i - 1], length(piece[i - 1]) - 3) ~ /^[A-Za-z0-9_~.][A-Za-z0-9_~.][A-Za-z0-9_~.][0-9]$/ \
          && match(substr(piece[i], 1, 60), /^[A-Za-z0-9_~.-]+/) && RLENGTH >= 31 && RLENGTH <= 34 && looks_issued(substr(piece[i], 1, RLENGTH))) {
        secret_value = substr(piece[i], 1, RLENGTH)
        return "Azure client secret"
      }
  }
  return ""
}

# NAME_SECRET = "literal", in code, JSON, YAML, or an env file. `chunk` is short.
function assigned(chunk,    low, rest, name, value, quote, next_char, at, start, len) {
  low = tolower(chunk)
  rest = chunk
  while (match(low, /(secret|token|passw(or)?d|passwd|credentials?|mnemonic|seed[_ -]?phrase|(api|access|private|auth|encrypt|encryption|signing|master|account|client|storage|webhook|jwt|session|service|service_role|app|db)[_-]?key|_key)("|'|\])*[ \t]*(:=|=>|=|:)[ \t]*["'`]?/)) {
    at = (RSTART > 50) ? RSTART - 50 : 1
    name = substr(low, at, RSTART - at)
    # The words before the keyword belong to the name: next_public_ in next_public_api_key.
    len = RLENGTH; start = RSTART
    match(name, /[a-z0-9_.-]*$/)
    name = substr(name, RSTART) substr(low, start, len)
    quote = substr(name, length(name)); if (quote !~ /["'`]/) quote = ""
    rest = substr(rest, start + len); low = substr(low, start + len)
    if (index(substr(chunk, 1, 4300), "data-cf-beacon")) continue                       # shipped to every browser on purpose
    if (name ~ /public|publishable|anon|csrf|citation|cite_|verification|meta_key|indexnow|cf-beacon|websocket|search|fake|dummy|mock|example|sample|(alert|push|incident|event|cache|primary|foreign|sort|partition|site|project|object|dedupe|idempotency|page|write)[_-]?(key|token)/) continue
    if (name ~ /mnemonic|phrase/) {
      if (quote != "" && match(rest, /^[a-z]+( [a-z]+)+/) && substr(rest, RLENGTH + 1, 1) == quote && seed_phrase(substr(rest, 1, RLENGTH))) return "wallet recovery phrase"
      continue
    }
    if (!match(rest, /^[A-Za-z0-9+\/=_~-]+/) || RLENGTH < 20 || RLENGTH > 200) continue
    value = substr(rest, 1, RLENGTH)
    next_char = substr(rest, RLENGTH + 1, 1)
    # Unquoted, it must end the line: anything else is an expression, a path, or a call.
    if (quote != "" ? next_char != quote : (next_char !~ /^[ \t\r,;\\]?$/ || value ~ /^\//)) continue
    if (value ~ /^0x[0-9a-fA-F]+$/ && name !~ /private|secret|mnemonic/) continue        # an address or a hash
    if (value ~ /^(AIza|eyJ|pk[_-]|phc_|[sr]k_test_|sb_publishable_)/) continue             # judged above, or meant to be public or for tests
    if (known_test_key(value) || !looks_random(value)) continue
    secret_value = value
    at = name; gsub(/["':=> \t`]|\]/, "", at); sub(/^.*[.]/, "", at)
    return "random value in " substr(at, 1, 40)
  }
  return ""
}

# The published keys of the Anvil and Hardhat development nodes.
function known_test_key(s) {
  sub(/^0x/, "", s)
  return tolower(s) ~ /^(ac0974be|59c6995e|5de4111a|7c852118|47e179ec|8b3a350c|92db14e4|4bbbf85c|dbda1821|2a871d07)/
}

function seed_phrase(s,    n, i, p, seen, different) {
  n = split(s, p, " ")
  if (n < 12 || n > 24 || n % 3) return 0
  different = 0
  for (i = 1; i <= n; i++) {
    if (length(p[i]) < 3 || length(p[i]) > 8) return 0
    if (!(p[i] in seen)) different++
    seen[p[i]] = 1
  }
  if (different < n - 2 || s ~ /^(legal winner thank|letter advice cage|candy maple cake|word)/) return 0
  secret_value = s
  return 1
}

function find_secret(text,    label, n, i, line, at, long) {
  if (!rules) load_rules()
  secret_value = ""
  if (index(text, "PRIVATE KEY") && private_key(text)) return "private key"
  if (index(text, "://") && index(text, "@") && url_password(text)) return "password in a URL"
  # Everything but a recovery phrase holds 20 such characters in a row. Most lines do not.
  long = (text ~ /[A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-][A-Za-z0-9_.+\/=~-]/)
  if (!long && !index(text, "nemonic") && !index(text, "NEMONIC") && !index(text, "hrase") && !index(text, "HRASE")) return ""
  if (long && (label = prefixed(text)) != "") return label
  if (long && (label = structured(text)) != "") return label
  if (text !~ /[sS][eE][cC][rR][eE][tT]|[tT][oO][kK][eE][nN]|[pP][aA][sS][sS]|[kK][eE][yY]|[cC][rR][eE][dD][eE]|[mM][nN][eE][mM][oO]|[pP][hH][rR][aA][sS][eE]/) return ""
  n = split(text, line, "\n")
  for (i = 1; i <= n; i++) {
    if (line[i] !~ /[a-zA-Z]("|'|\]| |\t)*[:=]/) continue
    # A minified file is one long line: read it in overlapping pieces.
    for (at = 1; at <= length(line[i]); at += 4000)
      if ((label = assigned(substr(line[i], at, 4300))) != "") return label
  }
  return ""
}
