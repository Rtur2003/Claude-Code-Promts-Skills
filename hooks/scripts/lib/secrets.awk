# Finds live-looking credentials. find_secret(text) returns a label, or "" if none, and
# puts the value it found in `secret_value`. Never print that value.
# A rule is: label, literal prefix, allowed characters after it, minimum length after it.
# No regex intervals: older mawk releases do not support them.
# This file is identical in hooks/scripts/lib/ and the deterministic-checks skill
# (tests/test_repo_consistency.py enforces it), so each can be copied on its own.

function add_rule(label, prefix, chars, min) {
  rules++
  rule_label[rules] = label; rule_prefix[rules] = prefix
  rule_chars[rules] = "^[" chars "]+"; rule_min[rules] = min
}

function load_rules(    alnum, word) {
  alnum = "A-Za-z0-9"; word = "A-Za-z0-9_-"
  add_rule("AWS access key", "AKIA", "A-Z0-9", 16)
  add_rule("AWS temporary key", "ASIA", "A-Z0-9", 16)
  add_rule("Anthropic API key", "sk-ant-", word, 24)
  add_rule("OpenAI project key", "sk-proj-", word, 24)
  add_rule("OpenAI service key", "sk-svcacct-", word, 24)
  add_rule("OpenAI admin key", "sk-admin-", word, 24)
  add_rule("OpenRouter key", "sk-or-v1-", word, 24)
  add_rule("API key (sk-)", "sk-", alnum, 20)
  add_rule("GitHub token", "ghp_", alnum, 36)
  add_rule("GitHub token", "gho_", alnum, 36)
  add_rule("GitHub token", "ghu_", alnum, 36)
  add_rule("GitHub token", "ghs_", alnum, 36)
  add_rule("GitHub token", "ghr_", alnum, 36)
  add_rule("GitHub fine-grained token", "github_pat_", "A-Za-z0-9_", 60)
  add_rule("GitLab token", "glpat-", word, 20)
  add_rule("Stripe live secret key", "sk_live_", alnum, 20)
  add_rule("Stripe live restricted key", "rk_live_", alnum, 20)
  add_rule("Webhook signing secret", "whsec_", "A-Za-z0-9+/=", 24)
  add_rule("Slack token", "xoxb-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxp-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxa-", "A-Za-z0-9-", 20)
  add_rule("Slack token", "xoxs-", "A-Za-z0-9-", 20)
  add_rule("Slack app token", "xapp-", "A-Za-z0-9-", 20)
  add_rule("Slack webhook URL", "hooks.slack.com/services/T", "A-Za-z0-9/", 36)
  add_rule("Google API key", "AIza", word, 35)
  add_rule("npm token", "npm_", alnum, 36)
  add_rule("PyPI token", "pypi-AgEI", word, 50)
  add_rule("Hugging Face token", "hf_", alnum, 34)
  add_rule("SendGrid key", "SG.", "A-Za-z0-9_.-", 60)
  add_rule("DigitalOcean token", "dop_v1_", "a-f0-9", 64)
  add_rule("Groq key", "gsk_", alnum, 40)
  add_rule("xAI key", "xai-", alnum, 60)
  add_rule("Supabase secret key", "sb_secret_", word, 24)
  add_rule("Shopify token", "shpat_", "a-fA-F0-9", 32)
}

# Documented placeholders and obvious fillers are not credentials.
function is_placeholder(s) {
  s = tolower(s)
  return s ~ /example|placeholder|redacted|your[-_]|xxxxxxxx|00000000|11111111|aaaaaaaa|123456789012345|1234567890abcdef|abcdefghijklmnop/
}

# A private key needs key material after its header, so code that only looks for the header
# is left alone. A header that ends the text counts: a line-by-line scan sees no more.
function private_key(text,    rest) {
  while (match(text, /-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----/)) {
    secret_value = substr(text, RSTART, RLENGTH)
    text = substr(text, RSTART + RLENGTH)
    if (text ~ /^[ \t\r\n]*$/) return 1
    rest = substr(text, 1, 400)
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

function find_secret(text,    r, rest, at, before, value) {
  if (!rules) load_rules()
  secret_value = ""
  if (index(text, "PRIVATE KEY") && private_key(text)) return "private key"
  for (r = 1; r <= rules; r++) {
    if (index(text, rule_prefix[r]) == 0) continue
    # Firebase web configuration ships this key to every browser on purpose.
    if (rule_prefix[r] == "AIza" && text ~ /authDomain/) continue
    rest = text; before = ""
    while ((at = index(rest, rule_prefix[r])) > 0) {
      if (at > 1) before = substr(rest, at - 1, 1)
      if (at > 2 && substr(rest, at - 2, 2) ~ /^\\[nrt]$/) before = " "      # "\nKEY" in source code
      rest = substr(rest, at + length(rule_prefix[r]))
      if (before !~ /[A-Za-z0-9_-]/ && match(rest, rule_chars[r]) && RLENGTH >= rule_min[r]) {
        value = substr(rest, 1, RLENGTH)
        # Words such as a CSS class have no digit; these random keys practically always do.
        if (!is_placeholder(rule_prefix[r] value) && (value ~ /[0-9]/ || rule_prefix[r] !~ /^(sk-|hf_|gsk_)$/)) {
          secret_value = value
          return rule_label[r]
        }
      }
      before = substr(rule_prefix[r], length(rule_prefix[r]), 1)
    }
  }
  return ""
}
