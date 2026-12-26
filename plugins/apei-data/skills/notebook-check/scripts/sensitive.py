"""Credentials and personal data in cell outputs. It returns labels and counts, never a value.

Standard library only, Python 3.10 or newer.
"""

import re

_WORD, _HEX = "[A-Za-z0-9_-]", "[a-f0-9]"
# label, prefix, characters after it, least number of them. Formats that only one vendor uses.
_PREFIXES = (
    ("AWS access key", "AKIA", "[A-Z0-9]", 16), ("AWS temporary key", "ASIA", "[A-Z0-9]", 16), ("Google API key", "AIza", _WORD, 35), ("Google access token", r"ya29\.", _WORD, 40),
    ("Azure storage key", "AccountKey=", "[A-Za-z0-9+/=]", 80), ("Anthropic API key", "sk-ant-", _WORD, 24), ("OpenAI key", "sk-proj-", _WORD, 24), ("OpenAI key", "sk-svcacct-", _WORD, 24),
    ("OpenRouter key", "sk-or-v1-", _WORD, 24), ("API key (sk-)", "sk-", "[A-Za-z0-9]", 32), ("Hugging Face token", "hf_", "[A-Za-z0-9]", 34), ("Replicate token", "r8_", "[A-Za-z0-9]", 37),
    ("Groq key", "gsk_", "[A-Za-z0-9]", 40), ("LangSmith key", "lsv2_[ps][tk]_", "[a-f0-9_]", 40), ("Pinecone key", "pcsk_", "[A-Za-z0-9_]", 40), ("GitHub token", "gh[pousr]_", "[A-Za-z0-9]", 36),
    ("GitHub fine-grained token", "github_pat_", "[A-Za-z0-9_]", 60), ("GitLab token", "glpat-", "[A-Za-z0-9_.-]", 20), ("Databricks token", "dapi", _HEX, 32), ("Slack token", "xox[bpas]-", "[A-Za-z0-9-]", 20),
    ("Stripe live key", "[sr]k_live_", "[A-Za-z0-9]", 20), ("Supabase secret key", "sb_secret_", _WORD, 24), ("SendGrid key", r"SG\.", "[A-Za-z0-9_.-]", 60), ("PyPI token", "pypi-AgEI", _WORD, 50),
    ("npm token", "npm_", "[A-Za-z0-9]", 36), ("Weights & Biases key", "wandb_v1_", "[A-Za-z0-9_]", 40), ("Kaggle token", "KGAT_", "[a-f0-9]", 32),
)
_KEYS = re.compile("|".join(f"(?P<k{n}>(?<![A-Za-z0-9_-]){prefix}{chars}{{{least},400}})" for n, (_, prefix, chars, least) in enumerate(_PREFIXES)))
_PRIVATE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:\\n|\s)+[A-Za-z0-9+/]{40}")
_URL = re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb|redis|rediss|amqps?|mssql|snowflake|https?)(?:\+\w+)?://([^\s:/@'\"<>]{1,80}):([^\s@'\"<>/{}$%*]{6,100})@([\w.-]+)")
_FILLER = re.compile(r"example|placeholder|redacted|your[-_]|x{6}|0{6}|1{8}|a{8}|12345678|01234567|abcdefgh|abc123|deadbeef|changeme|replace|dummy|fake|sample|insert[-_]|\*{3}|\.{3}|EXAMPLE", re.I)


def secret_in(text):
    """The label of the first live-looking credential, or an empty string."""
    for match in _KEYS.finditer(text):
        value = match.group()
        if re.search(r"(?:Credential|AccessKeyId|access_key_id)=$", text[max(0, match.start() - 24):match.start()], re.I):
            continue  # the id in a signed download link, without the secret
        if not _FILLER.search(value) and len(set(value)) >= 12 and re.search(r"\d", value):
            return _PREFIXES[int(match.lastgroup[1:])][0]
    if _PRIVATE.search(text):
        return "private key"
    for user, password, host in _URL.findall(text):
        if "." in host and not re.search(r"^(?:127\.|0\.|10\.|192\.168\.)|(?:^|\.)example\.|\.(?:local|localhost|internal|test|invalid)$", host) and not _FILLER.search(password) \
                and password.lower() != user.lower() and re.search(r"\d", password) and re.search(r"[A-Za-z]", password) and not re.search(r"pass|secret|token", password, re.I):
            return "password in a connection string"
    return ""


_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9][\w.+-]{0,63}@((?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24})(?![\w-]|\.\w)")
_NOBODY = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)(?:\.|$)|noreply|no-reply|^(?:email|domain|company|mail|foo|bar|acme|x|y|abc|xyz|users\.noreply\.github)\.|\.(?:png|jpe?g|gif|svg|py|js|css|json|local|internal)$", re.I)
_ROLE = re.compile(r"^(?:info|support|contact|admin|sales|help|hello|team|press|office|noreply|no-reply|donotreply|root|user|test|email|name|you|your\w*|git|postmaster|webmaster|feedback|security|legal|privacy|jobs|careers)@", re.I)
_PHONE_WORD = re.compile(r"\b(?:phone|telephone|mobile|cell_?phone|telefon|gsm|tel_?no)", re.I)
_PHONE = re.compile(r"(?<![\w.+-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})[ .-]\d{3}[ .-]?\d{2}[ .-]?\d{2}(?![\w.-])|(?<![\w.])\+\d{10,14}(?!\w)")
_IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<![\d.])(?:4\d{3}|5[1-5]\d\d|3[47]\d\d)(?:([ -])\d{4}\1\d{4}\1\d{4}|\d{12}|[ -]\d{6}[ -]\d{5})(?![\d.])")
_CARD_WORD = re.compile(r"\b(?:card|credit|kart|cc_?num|pan)\b|card_|_card|creditcard", re.I)
_SSN = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])")
_SSN_WORD = re.compile(r"\bssn\b|social.?security|_ssn", re.I)


def luhn(number):
    digits = [int(c) for c in number if c.isdigit()]
    doubled = [d * 2 - 9 * (d > 4) for d in digits[-2::-2]]
    return (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


def iban(text):
    text = text.replace(" ", "")
    if not 15 <= len(text) <= 34:
        return False
    return int("".join(str(int(c, 36)) for c in text[4:] + text[:4])) % 97 == 1


def personal_in(text):
    """{kind: set of hashes} for personal data; the values themselves are not returned."""
    found = {}

    def add(kind, value):
        found.setdefault(kind, set()).add(hash(value.lower()))
    if "@" in text:
        for match in _EMAIL.finditer(text):
            if not _NOBODY.search(match.group(1)) and not _ROLE.match(match.group()):
                add("e-mail address", match.group())
    if _PHONE_WORD.search(text):
        for match in _PHONE.finditer(text):
            add("phone number", match.group())
    for match in _IBAN.finditer(text):
        if iban(match.group()):
            add("IBAN", match.group())
    if _CARD_WORD.search(text):
        for match in _CARD.finditer(text):
            if luhn(match.group()) and len(set(match.group())) > 4:
                add("payment card number", match.group())
    if _SSN_WORD.search(text):
        for match in _SSN.finditer(text):
            add("US social security number", match.group())
    return found
