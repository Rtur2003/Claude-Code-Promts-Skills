"""Makes text from inspected files safe to print: no credentials, no control characters, no workflow commands.

The original is shared/apei_mask.py; apei_report.py uses it for every finding. Edit the original, then run
`python3 tools/sync_shared.py`. Standard library only.
"""

import os
import re

ISSUED = re.compile(  # prefixes that only a credential has; the part after them is long and holds a digit
    r"(?<![A-Za-z0-9_-])(sk-(?:ant-(?:api\d\d-)?|proj-|svcacct-|admin-|or-v1-|(?=[A-Za-z0-9]{20}))|AKIA|ASIA|AIza|GOCSPX-|gh[pousr]_|github_pat_|gl(?:pat|dt|rt|ptt|cbt|oas|agent|soat)-"
    r"|xox[abeoprs]-|xapp-|[rs]k_(?:live|test)_|whsec_|hf_|npm_|pypi-|SG\.|hv[sb]\.|dp\.[cps][at]\.|do[opr]_v1_|sntry[usm]_|sb_secret_|sbp_|glsa_|shp(?:at|ca|pa|ss)_|sq0(?:atp|csp)-"
    r"|dckr_[op]at_|gsk_|xai-|pplx-|r8_|lsv2_[ps][kt]_|pscale_(?:pw|tkn|oauth)_|AGE-SECRET-KEY-|NRAK-|PMAK-|lin_api_|ntn_|figd_|AT[AC]TT3|xkeysib-|eyJ)"
    r"([A-Za-z0-9_+/=.-]{16,}|[A-Za-z0-9_+/=.-]{4,}(?=\.\.\.|\u2026|$))")
IN_ADDRESS = re.compile(r"(://[^\s/:@\"'<>]{0,200}:)([^\s/@\"'<>]{3,200})(?=@)")
KEY_BLOCK = re.compile(r"(-----BEGIN [A-Z ]{0,30}PRIVATE KEY(?: BLOCK)?-----)(?:\\[nr]|[A-Za-z0-9+/=\s]){8,}")
NAMED = re.compile(r"""(?i)((?:(?<!-)--?[\w-]{0,40})?(?:pass(?:word|wd|phrase)|passwd|(?<![a-z])pwd|secret|token|(?:api|access|private|auth|account|signing|encryption)[_-]?key|credential)s?["'\]]{0,2}\s{0,3}(?::=|=>|[=:])\s{0,3}(["'`]?))([^\s"'`,;)}\]]{6,300})""")
HIDDEN = "***"
UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


def mask(text):
    """The text without credentials: known key formats, passwords in addresses, and values that a name gives away."""
    text = str(text)
    if "BEGIN" in text:
        text = KEY_BLOCK.sub(r"\1" + HIDDEN, text)
    text = ISSUED.sub(lambda m: m[1] + HIDDEN if re.search(r"\d", m[2]) else m[0], text)
    if "://" in text:
        text = IN_ADDRESS.sub(lambda m: m[0] if is_reference(m[2]) else m[1] + HIDDEN, text)
    return NAMED.sub(lambda m: m[1] + HIDDEN if is_value(m[1], m[2], m[3], m.string[m.end():m.end() + 1]) else m[0], text)


def is_reference(value):
    """A variable, a call, or a placeholder in the place of a credential."""
    return bool(re.match(r"\$[A-Za-z_{(\[]|%[A-Za-z(]|[<{\[(]|[@&][A-Za-z_]\w*$|x{3}|arn:|vault:|op:|(?:\.{0,2}|~)/[a-z][\w.-]*(?:/|\.\w{1,5}$)|[A-Za-z_][\w.:>-]*[\[(]", value)
                or re.search(r"\$\{|\{\{|\*\*\*|\.\.\.|\u2026", value) or re.fullmatch(r"[A-Za-z_]\w*(?:(?:\.|->|::)[A-Za-z_]\w*)+", value))


def is_value(name, quote, value, after=""):
    """True when what follows `name=` is a literal. `token=user_token` and `password: string` are code, and
    "change-password": "Alterar senha" is a label."""
    if is_reference(value) or quote and after == " " and re.sub(r"[-']", "", value).isalpha():
        return False
    words = re.fullmatch(r"[A-Za-z]+(?:[_-][A-Za-z]+)*[_-]?\d{0,2}", value)
    if "pass" in name.lower() or "pwd" in name.lower():
        literal = quote or name.startswith("-") or re.match(r"[A-Z_-]+[=:]", name)
        return bool(literal and not re.fullmatch(r"(?i)strings?|passwords?|required|optional|invalid", value) or not words and re.search(r"[\d\W]", value))
    return not words and len(value) >= 8 and bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value))


def visible(text):
    """Control characters, text direction marks, and bytes that are no UTF-8, written as \\u001b. A file
    must not be able to move the cursor and paint over a finding. The result is valid inside JSON too."""
    return UNSAFE.sub(lambda m: f"\\u{ord(m[0]):04x}", text)


def flat(text):
    """A file name on one line."""
    return visible(str(text)).replace("\n", "\\n").replace("\t", "\\t")


def no_commands(text):
    """In a GitHub workflow the runner obeys lines that start with `::` and text such as `##[group]`."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return text
    return re.sub(r"(?m)^([^\S\n]*)(?=::)", r"\1\\", text).replace("##[", "#\\#[")
