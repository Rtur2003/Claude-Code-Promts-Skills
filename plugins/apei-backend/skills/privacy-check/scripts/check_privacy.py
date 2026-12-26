#!/usr/bin/env python3
"""Finds personal data and credentials on their way into logs, and new places that data is sent to.

    check_privacy.py --base main    what this branch added (log calls, new hosts, trackers, personal columns)
    check_privacy.py                the whole project: log calls and an inventory of trackers
    check_privacy.py src/api.py     one file or folder

It names variables such as `user.email`, never a value. No network, nothing is executed.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from destinations import HOSTS, PACKAGES, hosts_in  # noqa: E402
from lexcode import LANGUAGES, closing, script_only, split, tokenize  # noqa: E402

TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|specs|testdata|fixtures?|__fixtures__|__mocks__|mocks?|e2e|cypress|playwright|benchmarks?|node_modules|vendor|third_party|dist|build)/|"
                  r"[._-](?:test|tests|spec|stories|mock|e2e)\.\w+$|(?:^|/)(?:test_[^/]*|conftest)\.py$|(?:Test|Tests|Spec)\.(?:java|kt|cs|php)$|_test\.go$|\.min\.js$", re.I)
DOCS = re.compile(r"(?:^|/)(?:docs?|examples?|samples?|storybook)/|\.(?:md|mdx|rst|txt|svg|lock|map|snap|po|pot|csv)$|(?:^|/)(?:LICENSE|NOTICE|CHANGELOG)[^/]*$|-lock\.\w+$|(?:^|/)(?:go\.sum|composer\.lock|yarn\.lock)$", re.I)

# Files that a person runs in a terminal: what they print goes to that person, not to a log.
COMMAND = re.compile(r"(?:^|/)(?:scripts?|tools?|bin|cli|cmd|seeds?|management|extra|examples?|playground)/|(?:^|/)(?:setup|manage|cli)\.\w+$")

# ---------------------------------------------------------------- names

CREDENTIAL = re.compile(r"(?:^|_)(?:password|passwd|passphrase|pwd|secret|client_secret|api_?key|secret_key|access_key|private_key|encryption_key|signing_key|master_key|service_key|service_role_key|"
                        r"passcode|jwt|credentials?|authorization|auth_header|otp|totp_secret|cvv|cvc|card_number|credit_card|"
                        r"connection_string|database_url|cookies?|pin_code|recovery_codes?|mnemonic|seed_phrase)$")
# `github_token`, `cardToken`, `bot_token`: a word in front of `token` makes it a credential, unless the word belongs to a
# parser, a language model, paging, a design system, cancellation, or a currency.
TOKEN = re.compile(r"(?:^|_)([a-z0-9]+)_token$")
OTHER_TOKEN = set("""
    a an any each every the this that some one single other another same new old raw sub empty null bad good parsed matched matching expected unexpected actual current cur curr
    next prev previous first last left right top start end begin stop open close opening closing inner outer peek lookahead ahead
    max min num per total avg average remaining used input output prompt completion reasoning thinking cached cache generated predicted sampled draft target decoder encoder
    eos bos pad unk sep cls mask special image audio video text word chunk think tool model vocab stop turn
    string str number num identifier ident keyword comment whitespace space newline indent dedent eof eol operator op punctuation delimiter separator quote paren bracket brace semicolon colon comma
    equals equal dot arrow name type literal value kind variable command option flag line regex block tag heading list fence inline html css js json yaml markdown md syntax lexer lex code math link
    page paging pagination continuation continue cursor sync resume offset seek watermark change delta
    design color colour theme style font spacing radius shadow alias semantic
    cancellation cancel abort stopping shutdown lock fencing lease change concurrency
    base in out from to reward staking collateral lp fee gas native wrapped erc erc20 erc721 nft pool swap meme governance underlying asset
    query search term index node placeholder template filter match
""".split())
PERSONAL = re.compile(r"(?:^|_)(?:e?mail|email_address|emails|phone|phone_number|mobile_number|ssn|social_security_number|national_id|passport_number|date_of_birth|birth_?date|birthday|dob|"
                      r"first_name|last_name|full_name|surname|street_address|home_address|billing_address|shipping_address|postal_address|iban|tax_id|salary|diagnosis|ip_address|latitude|longitude)$")
COLUMN = re.compile(r"^(?:e?mail|email_address|phone|phone_number|mobile|ssn|national_id|passport_number|date_of_birth|birth_?date|dob|first_name|last_name|full_name|street_address|home_address|"
                    r"address_line_?1|iban|tax_id|ip_address|gender|ethnicity|religion|health_\w+|diagnosis)$")
# A name that says something about the value is not the value.
ABOUT = re.compile(r"^(?:unresolved|unknown|unset|has|is|was|had|should|can|needs?|missing|invalid|valid|num|count|total|max|min|len|no|requires?|use|using|show|hide|enable[d]?|disable[d]?|masked|redacted|hashed|encrypted|"
                   r"safe|sanitized|obfuscated|anonymi[sz]ed|truncated|default|on|handle|send|reset|update|validate|verify|check|hash)_|(?:^|_)err(?:or)?_|"
                   r"_(?:count|counts|id|ids|length|len|size|type|types|name|names|hash|hashed|digest|enabled|disabled|expires?|expiry|expiration|expires_(?:at|in)|at|status|state|url|uri|path|file|valid|"
                   r"verified|exists|present|provider|prefix|template|templates|subject|error|errors|usage|limit|limits|ttl|age|policy|field|fields|column|columns|format|config|settings|service|client|"
                   r"manager|repository|store|domain|env|var|ref|arn|version|index|key_name|required|set|sent|result|results|response|count_\w+)$|_header_|_field_|_column_|(?:^|_)attribute_|_ids_|_without_")
MASKING = re.compile(r"mask|redact|hash|sha\d|md5|hmac|digest|obfuscat|anonymi|pseudonymi|sanitiz|scrub|censor|encrypt|truncat|bool|typeof|isset|empty|strlen|count|^len$|length|size|exists|presen|nil\?|isnil|"
                     r"isempty|isblank|is_null|has|^is[A-Z_]|omit|without|exclude|sizeof|fingerprint|last4|^type$|keys$|safe|domain|isnullorempty|hidden", re.I)
WHOLE = re.compile(r"^(?:req|request|httpRequest|http_request|ctx\.req|ctx\.request|c\.req|event\.request)$")
GO_REQUEST = re.compile(r"^(?:\w+\.)*(?:r|req|request|Request)\.(?:Header|PostForm|Form)$")  # net/http: `r.Header`, `c.Request.Header`
HEADERS = re.compile(r"(?:^|\.)(?:headers|rawHeaders|getHeaders|header_dict|request_headers|req_headers)$")
BODY = re.compile(r"^event\.body$|^(?:req|request|ctx\.request|ctx|c\.req|self\.request|flask\.request)\.(?:body|rawBody|form|data|json|POST|params|cookies|COOKIES|META|session|get_json|values|FormValue|PostForm|Form)$")
WHOLE_USER = re.compile(r"^(?:(?:req|request|ctx|context|this|self|res\.locals|locals|data|session|auth|credential|result|Current|c|payload)\.)?(?:user|currentUser|current_user|customer|patient|employee|account|session|profile|userData|user_data|userInfo|user_info|credentials)$")


FULL = re.compile(r"^(?:(?:user|customer|patient|employee|member|contact|new)_)?(?:first_name|last_name|full_name|national_id|tax_id)$")
# `errors.password` holds the text of a form error, not the password.
FORM_STATE = re.compile(r"(?:^|_)(?:errors?|touched|dirty_fields|labels?|placeholders?)$")


def words(name):
    """userEmail, UserEmail, user-email -> user_email"""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name.strip("@$")).replace("-", "_")
    return name.lower().strip("_")


def kind_of(name):
    """"credential", "personal", or an empty string for the last part of a variable path."""
    plain = words(name)
    if plain == "reset_token":  # a noun here, although `reset_` otherwise starts the name of a switch
        return "credential"
    if FULL.search(plain):  # these end like the name of something, and are personal data
        return "personal"
    if ABOUT.search(plain):
        return ""
    token = TOKEN.search(plain)
    if token and token.group(1) not in OTHER_TOKEN and not token.group(1).isdigit():
        return "credential"
    return "credential" if CREDENTIAL.search(plain) else "personal" if PERSONAL.search(plain) else ""


class Logged:
    """What one log call hands over."""

    def __init__(self):
        self.credentials, self.personal, self.whole = [], [], []

    def add(self, path, dump):
        """`path` is a dotted variable; `dump` says that this language prints all fields of an object."""
        holder, _, last = path.rpartition(".")
        kind = "" if FORM_STATE.search(words(holder.rsplit(".", 1)[-1])) else kind_of(last)
        if HEADERS.search(path) and re.match(r"(?:\w+\.)*(?:req|request|headers?|ctx|c|event|self)\b", path, re.I) and not re.search(r"^res|response", path, re.I):
            self.whole.append((path, "request headers, which hold cookies and tokens"))
        elif GO_REQUEST.match(path):
            self.whole.append((path, "request headers, which hold cookies and tokens" if last == "Header" else "a whole request body or session"))
        elif BODY.match(path):
            self.whole.append((path, "a whole request body or session"))
        elif kind == "credential":
            self.credentials.append(path)
        elif kind == "personal" and not last.isupper():  # an address in the configuration is not a person
            self.personal.append(path)
        elif dump and WHOLE.match(path):
            self.whole.append((path, "the whole request"))
        elif dump and WHOLE_USER.match(path) and not re.match(r"(?:service|cloud|storage)", path, re.I):
            self.whole.append((path, "a whole record of a person"))


def report_call(report, name, line, logged, lines, call, terminal=False):
    shown = lambda items: ", ".join(f"`{i}`" for i in dict.fromkeys(items))
    if logged.credentials and terminal:
        report.add("MEDIUM", "credential-in-log", name, line, f"{call} prints {shown(logged.credentials)}. In a terminal only the person who runs it sees that, but a CI job keeps its output. "
                   "Print it only on request, or write it to a file that git ignores.", allow_in=lines)
    elif logged.credentials:
        report.add("HIGH", "credential-in-log", name, line, f"{call} writes {shown(logged.credentials)} to the log. Logs are copied to more people and systems than the database. Leave it out, "
                   "and replace the value if this has already run in production.", allow_in=lines)
    if logged.whole:
        path, what = logged.whole[0]
        report.add("MEDIUM", "whole-object-in-log", name, line, f"{call} writes `{path}`, {what}. Log the few fields you need, by name.", allow_in=lines)
    if logged.personal:
        report.add("MEDIUM", "personal-data-in-log", name, line, f"{call} writes {shown(logged.personal)} to the log. Use an internal id instead, or mask it: a deletion request has to reach the logs too.", allow_in=lines)


# ---------------------------------------------------------------- Python

PY_LOGGER = re.compile(r"^(?:\w+\.)*_{0,2}(?:log|logger|logging|LOG|LOGGER|log_\w+|\w+_logger|\w+_log|structlog|loguru|audit_log)$")
PY_LEVEL = {"debug", "info", "warning", "warn", "error", "critical", "exception", "log", "fatal", "trace", "success", "msg"}


def dotted(node):
    parts = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            parts.append(node.slice.value)
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            parts.append(node.args[0].value)
            node = node.func.value
        elif isinstance(node, ast.Name):
            return ".".join([node.id, *reversed(parts)])
        else:
            return ".".join(["", *reversed(parts)]).lstrip(".") if parts else ""


def python_values(node, found):
    """Walks an argument down to the variables whose value ends up in the text."""
    if isinstance(node, (ast.Constant, ast.Compare, ast.Lambda)) or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return
    if isinstance(node, ast.Call):
        path = dotted(node)
        if path and not isinstance(node.func, ast.Name) and node.func.attr == "get" and node.args:
            found.add(path, False)
            return
        callee = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
        if MASKING.search(callee):
            return
        owner = dotted(node.func.value) if isinstance(node.func, ast.Attribute) else ""
        if callee in ("get_json", "json", "body", "form") and owner:
            found.add(f"{owner}.{callee}", False)
            return
        if callee in ("vars", "model_to_dict", "asdict") and node.args:
            found.add(dotted(node.args[0]), True)
            return
        if callee in ("model_dump", "dict", "to_dict", "__dict__") and owner:
            found.add(owner, True)
            return
        if callee in ("format", "join", "str", "repr", "dict", "dumps", "pformat", "strip", "lower", "upper", "encode", "decode", "replace", "list", "sorted", "set", "tuple"):
            if owner and callee not in ("join", "dumps"):
                python_values(node.func.value, found)
            for child in [*node.args, *[k.value for k in node.keywords]]:
                python_values(child, found)
        return
    if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
        path = dotted(node)
        if path.endswith(".__dict__"):
            found.add(path[:-9], True)
        elif path:
            found.add(path, False)
        return
    if isinstance(node, ast.IfExp):
        python_values(node.body, found)
        python_values(node.orelse, found)
        return
    if isinstance(node, ast.Dict):
        for value in node.values:
            python_values(value, found)
        return
    for child in ast.iter_child_nodes(node):
        python_values(child, found)


def check_python(report, name, text, keep):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        report.skip(name, f"Python {sys.version_info[0]}.{sys.version_info[1]} cannot parse it: {error}")
        return False
    lines, printed = text.splitlines(), COMMAND.search(name)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in PY_LEVEL and PY_LOGGER.match(dotted(node.func.value) or ""):
            call = f"{dotted(node.func.value).rsplit('.', 1)[-1]}.{node.func.attr}()"
        elif isinstance(node.func, ast.Name) and node.func.id == "print" and not printed and not any(k.arg == "file" for k in node.keywords):
            call = "print()"
        else:
            continue
        if not any(keep(name, n) for n in range(node.lineno, (node.end_lineno or node.lineno) + 1)):
            continue
        found = Logged()
        for argument in [*node.args, *[k.value for k in node.keywords if k.arg not in ("exc_info", "stack_info", "stacklevel")]]:
            python_values(argument, found)
        if call == "print()":
            found.personal, found.whole = [], []  # a command that prints an address to its user is not a log
        report_call(report, name, node.lineno, found, lines, call)
    return True


# ---------------------------------------------------------------- other languages

LOGGERS = {
    "js": (re.compile(r"^(?:console|logger|log|winston|pino|Logger|_logger|fastify\.log|req\.log|request\.log|app\.log|this\.logger|this\.log|ctx\.log|ctx\.logger|\w+Logger|\w+\.logger|\w+\.log)$"),
           {"log", "info", "warn", "error", "debug", "trace", "fatal", "verbose", "silly", "http", "dir", "table"}),
    "go": (re.compile(r"^(?:log|slog|logger|zap|logrus|\w+\.(?:log|logger|Log|Logger|sugar)|l|sugar|klog|glog)$"),
           {"Print", "Printf", "Println", "Fatal", "Fatalf", "Fatalln", "Panic", "Panicf", "Info", "Infof", "Infow", "Warn", "Warnf", "Warnw", "Error", "Errorf", "Errorw", "Debug", "Debugf", "Debugw", "Trace", "Tracef",
            "InfoContext", "ErrorContext", "WarnContext", "DebugContext"}),
    "java": (re.compile(r"^(?:log|logger|LOG|LOGGER|\w*Logger|\w+\.log|\w+\.logger|Log|Timber|System\.out|System\.err)$"),
             {"info", "warn", "error", "debug", "trace", "fine", "finer", "severe", "warning", "log", "d", "i", "w", "e", "v", "wtf", "println", "printf", "print"}),
    "ruby": (re.compile(r"^(?:Rails\.logger|logger|@logger|log|\w+\.logger)$"), {"info", "warn", "error", "debug", "fatal", "unknown"}),
    "php": (re.compile(r"^(?:Log|\$logger|\$log|\$this\.logger|\$this\.log|\w+\.logger|Logger)$"), {"info", "warning", "error", "debug", "notice", "critical", "alert", "emergency", "log", "write"}),
    "cs": (re.compile(r"^(?:_?logger|_?log|Log|Logger|Console|Debug|Trace|\w+\.Logger|this\._?logger)$"),
           {"LogInformation", "LogWarning", "LogError", "LogDebug", "LogTrace", "LogCritical", "Information", "Warning", "Error", "Debug", "Verbose", "Fatal", "WriteLine", "Write", "Info", "Warn"}),
}
LOGGERS["kotlin"] = LOGGERS["java"]
BARE = {"php": {"error_log", "syslog", "logger", "info"}, "go": {"println", "print"}, "js": set()}
# `fmt` writes to standard output: a log on a server, an answer to the user in a command.
GO_PRINT = {"Print", "Println", "Printf", "Fprint", "Fprintln", "Fprintf"}
GO_SERVER = re.compile(r"\bhttp\.(?:ResponseWriter|Handler|ListenAndServe)|\b(?:gin|echo|fiber|chi|grpc)\.(?:\*?Context|Ctx|New\w*|Default|Router)\b")
GO_COMMAND = re.compile(r"^package main\b|\"(?:flag|github\.com/(?:spf13/(?:cobra|pflag)|urfave/cli|alecthomas/kong|AlecAivazis/survey|manifoldco/promptui|charmbracelet)[\w/.-]*|golang\.org/x/term)\"", re.M)
JOIN = (".", "?.", "&.", "->", "?->", "::")
STOP = {"await", "async", "new", "return", "as", "const", "let", "var", "if", "unless", "null", "undefined", "true", "false", "nil"}


def values(tokens, found, language, direct=True):
    """The variables whose value ends up in the text of one argument. `direct` is false inside an object
    literal or a template, where a bare `user` is as often an id as a record."""
    for part in split(tokens):
        expression(part, found, language, direct)


def expression(tokens, found, language, direct=True):
    index = 0
    level, compares = 0, False
    for token in tokens:
        if token.kind == "op":
            level += (token.text in "([{") - (token.text in ")]}")
            compares = compares or level == 0 and token.text in ("===", "!==", "==", "!=", "<", ">", "<=", ">=", "!!", "=>")
    if compares and not any(t.text == "?" for t in tokens):
        return  # a comparison logs true or false, and a function is not called here
    ternary = next((n for n, t in enumerate(tokens) if t.kind == "op" and t.text == "?" and depth(tokens, n) == 0), -1)
    if ternary > 0 and language not in ("kotlin",):
        index = ternary + 1
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "str":
            if token.inner:
                values(token.inner, found, language, False)
        elif token.kind == "op" and token.text in ("{", "["):
            end = closing(tokens, index)
            for item in split(tokens[index + 1:end]):  # { key: value } or ['key' => value]
                colon = next((n for n, t in enumerate(item) if t.kind == "op" and t.text in (":", "=>") and depth(item, n) == 0 and "?" not in [x.text for x in item[:n]]), -1)
                spread = bool(item) and item[0].text == "..."
                expression(item[1:] if spread else item[colon + 1:] if colon > 0 else item, found, language, spread)
            index = end
        elif token.kind == "op" and token.text == "(":
            end = closing(tokens, index)
            values(tokens[index + 1:end], found, language, direct)
            index = end
        elif token.kind == "op" and token.text == "!":
            index = skip_path(tokens, index + 1, language) - 1
        elif token.kind == "id" and token.text not in STOP:
            end = skip_path(tokens, index, language)
            handle_path(tokens[index:end], found, language, direct)
            index = end - 1
        index += 1


def depth(tokens, end):
    return sum((t.text in "([{") - (t.text in ")]}") for t in tokens[:end] if t.kind == "op")


def skip_path(tokens, index, language=""):
    """The index after a.b?.c("x")["y"].d"""
    joins = JOIN[1:] if language == "php" else JOIN  # in PHP a dot joins strings
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "id" or token.kind == "num":
            index += 1
        elif token.text in ("(", "[") and index:
            index = closing(tokens, index) + 1
        else:
            break
        if index < len(tokens) and tokens[index].text in joins:
            index += 1
        elif index < len(tokens) and tokens[index].text in ("(", "["):
            continue
        elif index + 1 < len(tokens) and tokens[index].text in ("!", "!!") and tokens[index + 1].text in joins:
            index += 2
        else:
            break
    return index


def handle_path(tokens, found, language, direct):
    """One access path, with its calls: `user.email`, `JSON.stringify(user)`, `mask(user.email)`, `req.get("x")`."""
    names, index, called = [], 0, ""
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "id":
            names.append(token.text.lstrip("$@") or token.text)
        elif token.text == "(":
            end, called = closing(tokens, index), names[-1] if names else ""
            inside = tokens[index + 1:end]
            if MASKING.search(called):
                return
            passes = called in ("stringify", "String", "str", "inspect", "to_s", "toString", "json_encode", "print_r", "var_export", "Sprintf", "Sprint", "format", "Format", "valueOf", "concat", "Serialize",
                                "SerializeObject", "writeValueAsString", "String.format", "toJson", "Any", "Interface", "Stringer", "Errorf", "asJson")
            text_key = [t.text for t in inside if t.kind == "str"]
            if passes or called in ("String", "Any", "Str") and language == "go":
                values(inside, found, language)
                if called in ("to_s", "inspect", "toString", "toJson", "asJson", "valueOf") and len(names) > 1:
                    found.add(".".join(names[:-1]), True)
                return
            if called in ("get", "Get", "getHeader", "header", "fetch", "input") and len(text_key) == 1:
                names[-1] = text_key[0]
            elif re.match(r"get[A-Z]", called) and not inside:
                names[-1] = called[3:4].lower() + called[4:]
            elif re.match(r"(?:trim|toLowerCase|toUpperCase|lower|upper|strip|ToString|orElse|orEmpty|downcase|Value|Text)$", called):
                names.pop()
            else:
                return  # the result of some other function: not known
            index = end
        elif token.text == "[":
            end = closing(tokens, index)
            inside = tokens[index + 1:end]
            if len(inside) == 1 and inside[0].kind == "str":
                names.append(inside[0].text)
            elif language == "ruby" and len(inside) == 2 and inside[0].text == ":" and inside[1].kind == "id":  # params[:password]
                names.append(inside[1].text)
            index = end
        index += 1
    if names and MASKING.search(names[-1]) and len(names) > 1 and not CREDENTIAL.search(words(names[-1])):
        return
    if names:
        found.add(".".join(names), language in ("js", "php", "ruby") and (direct or len(names) > 1))


def check_tokens(report, name, text, language, keep):
    if not re.search(r"log|console|Timber|System\.(?:out|err)|Debug\.|Trace\.", text, re.I) and not (language == "go" and re.search(r"\bfmt\.F?[Pp]rint|\bprint(?:ln)?\(", text)):
        return True  # nothing in here can be a log call
    lines = text.splitlines()
    tokens = tokenize(script_only(text, Path(name).suffix.lower()), language)
    owner_pattern, methods = LOGGERS[language]
    index, for_a_person = 0, language == "go" and bool(COMMAND.search(name) or GO_COMMAND.search(text)) and not GO_SERVER.search(text)
    while index < len(tokens):
        token = tokens[index]
        if token.kind != "id":
            index += 1
            continue
        end, path = index + 1, [token.text]
        while end + 1 < len(tokens) and tokens[end].text in JOIN and tokens[end + 1].kind == "id":
            path.append(tokens[end + 1].text)
            end += 2
        if index and tokens[index - 1].text in JOIN or not (len(path) > 1 and path[-1] in methods and owner_pattern.match(".".join(path[:-1])) or len(path) == 1 and path[0] in BARE.get(language, ())
                                                               or language == "go" and path[0] == "fmt" and path[-1] in GO_PRINT):
            index = end
            continue
        if end < len(tokens) and tokens[end].text == "(":
            stop = closing(tokens, end)
            inside = tokens[end + 1:stop]
        elif language == "ruby":  # logger.info "..." without parentheses
            stop = end
            while stop < len(tokens) and (tokens[stop].line == token.line or tokens[stop - 1].text == ","):
                stop += 1
            inside = tokens[end:stop]
            cut = next((n for n, t in enumerate(inside) if t.kind == "id" and t.text in ("if", "unless")), len(inside))
            inside = inside[:cut]
            if inside and inside[0].text == "{":
                inside = inside[1:-1]
        else:
            index = end
            continue
        printed = language == "go" and path[0] in ("fmt", "print", "println")
        if printed and path[-1].startswith("F"):  # fmt.Fprintf(w, ...) answers the request
            if [t.text for t in inside[:2]] != ["os", "."] or len(inside) < 4 or inside[2].text not in ("Stdout", "Stderr"):
                index = end
                continue
            inside = inside[4:]
        last = tokens[min(stop, len(tokens) - 1)].line
        if any(keep(name, n) for n in range(token.line, last + 1)):
            found = Logged()
            values(inside, found, language)
            terminal = path[0] == "console" and bool(COMMAND.search(name)) or printed and for_a_person
            if printed:
                found.personal = []
            if ".".join(path[:-1]) in ("System.out", "System.err", "Console") or terminal:
                found.personal, found.whole = [], []
            report_call(report, name, token.line, found, lines, ".".join(path) + "()", terminal)
        index = max(stop, end)
    return True


# ---------------------------------------------------------------- where data goes

def check_destinations(report, root, names, added, only_new):
    """New hosts and trackers. Without a base it lists only the known trackers."""
    known = set()
    if only_new:
        base_text = apei_report.git(root, "grep", "-h", "-I", "-o", "-E", r"(https?|wss?)://[A-Za-z0-9.-]+", only_new, "--", ".") or ""
        known = {h for h in hosts_in(base_text)}
        known |= {".".join(h.split(".")[-2:]) for h in known}
    seen = {}
    for name in names:
        if DOCS.search(name) or TEST.search(name) or not re.search(r"\.(?:js|jsx|mjs|cjs|ts|tsx|vue|svelte|astro|html?|erb|ejs|hbs|php|py|rb|go|java|kt|kts|cs|swift|dart|rs|json|ya?ml|toml|env|xml|gradle|plist|properties|conf|tf)$|(?:^|/)\.env", name):
            continue
        rows = added.get(name, {}) if only_new else None
        if only_new and not rows:
            continue
        if rows is None:
            text = apei_report.read_text(root / name, 2_000_000)
            if text is None or "://" not in text and "//" not in text:
                continue
            rows = dict(enumerate(text.splitlines(), 1))
        for number, line in sorted(rows.items()):
            if "//" not in line or re.match(r"\s*(?://|#|\*|<!--|--)", line) or len(line) > 5000:
                continue
            for host in hosts_in(line):
                seen.setdefault(host, (name, number))
    fresh = []
    for host, (name, number) in sorted(seen.items(), key=lambda item: item[1]):
        tracker = next((label for suffix, label in HOSTS.items() if host == suffix or host.endswith("." + suffix)), "")
        if tracker and not (only_new and host in known):
            report.add("MEDIUM" if only_new else "LOW", "tracker", name, number, f"{host} ({tracker}) receives data about visitors or users. Check that the privacy notice names it, that consent comes first where the law asks for it, "
                       "and that no personal field is sent by accident.", allow_in=(apei_report.read_text(root / name) or "").splitlines())
        elif only_new and host not in known and ".".join(host.split(".")[-2:]) not in known:
            fresh.append((host, name, number))
    for host, name, number in fresh[:30]:
        report.add("LOW", "new-outbound-host", name, number, f"{host} is new in this repository. Check what is sent there and who runs it.", allow_in=(apei_report.read_text(root / name) or "").splitlines())
    if len(fresh) > 30:
        report.note(f"{len(fresh) - 30} more new hosts are not listed.")


def check_packages(report, root, names, added, only_new):
    """Analytics and session-recording SDKs in manifests."""
    for name in names:
        base = name.rsplit("/", 1)[-1]
        if TEST.search(name) or not re.fullmatch(r"package\.json|requirements[\w.-]*\.txt|pyproject\.toml|Gemfile|go\.mod|composer\.json|Podfile|pubspec\.yaml|build\.gradle(?:\.kts)?", base):
            continue
        rows = added.get(name, {}) if only_new else dict(enumerate((apei_report.read_text(root / name) or "").splitlines(), 1))
        before = apei_report.show(root, only_new, name) or "" if only_new else ""
        for number, line in sorted(rows.items()):
            for pattern, label in PACKAGES:
                match = pattern.search(line)
                if match and match.group(0) not in before:
                    report.add("MEDIUM" if only_new else "LOW", "tracker-sdk", name, number, f"{label} is " + ("new here" if only_new else "used here") + ". It sends events, and often device and network data, to another company. "
                               "Check the privacy notice, the consent step, the data processing agreement, and that text and inputs are masked.", allow_in=(apei_report.read_text(root / name) or "").splitlines())
                    break


SCHEMA_FILE = re.compile(r"(?:^|/)(?:migrations?|migrate|versions|models?|entities|schema)/|(?:^|/)(?:models?|schema|entities)\.\w+$|\.(?:sql|prisma)$", re.I)
RETENTION = re.compile(r"retention|delete_?account|account_?deletion|erase|erasure|gdpr|anonymi[sz]e|pseudonymi[sz]e|purge|right.to.be.forgotten|data_?deletion", re.I)


def check_columns(report, root, names, added):
    """Personal columns that a change adds, when nothing in the change says how they are deleted."""
    found, speaks = [], False
    for name, rows in added.items():
        if DOCS.search(name) and not name.endswith((".md", ".sql")) or TEST.search(name):
            continue
        speaks = speaks or any(RETENTION.search(line) for line in rows.values())
        if not SCHEMA_FILE.search(name) or name.endswith(".md"):
            continue
        for number, line in sorted(rows.items()):
            match = re.match(r"""\s*(?:ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?)?["'`]?(\w+)["'`]?\s*(?::\s*Mapped|=\s*(?:models\.\w*Field|(?:db\.|sa\.)?Column|mapped_column)\(|\s(?:VARCHAR|TEXT|CHAR|DATE|INET|CITEXT|BYTEA|String|DateTime)\b|:\s*(?:varchar|text|char|date)\()""", line, re.I) \
                or re.search(r"""ADD\s+(?:COLUMN\s+)?["'`]?(\w+)["'`]?\s+\w""", line, re.I) or re.search(r"""add_column\s*\(?\s*:\w+,\s*:(\w+)|\bt\.\w+\s+:(\w+)|sa\.Column\(\s*["'](\w+)["']|name=["'](\w+)["'],?\s*$""", line)
            column = next((g for g in match.groups() if g), "") if match else ""
            if column and COLUMN.match(words(column)):
                found.append((name, number, column))
    if found and not speaks:
        name, number, _ = found[0]
        columns = ", ".join(dict.fromkeys(c for _, _, c in found))
        report.add("LOW", "personal-column", name, number, f"New personal column(s): {columns}. Nothing in this change says how long the data is kept or how it is deleted with the account. "
                   "Add it to the deletion and export code, or note where that happens.", allow_in=(apei_report.read_text(root / name) or "").splitlines())


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="Finds credentials and personal data in log calls, and new hosts, trackers, and personal columns in a change.")
    parser.add_argument("paths", nargs="*", default=["."], help="folders or files (default: the current folder)")
    parser.add_argument("--base", metavar="REF", help="only what was added since the branch left REF")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("privacy-check")
    given = [Path(p) for p in args.paths]
    for path in given:
        if not path.exists():
            report.skip(path, "does not exist")
    given = [p for p in given if p.exists()]
    if not given:
        return report.finish(args)
    root = given[0] if len(given) == 1 and given[0].is_dir() else Path(".")
    names = []
    try:
        for path in given:
            if path.is_dir():
                prefix = "" if path == root else path.as_posix().rstrip("/") + "/"
                names += [prefix + n for n in apei_report.walk(path, args.exclude)]
            else:
                names.append(path.as_posix())
    except re.error as error:
        parser.error(f"--exclude: {error}")
    explicit = {p.as_posix() for p in given if p.is_file()}
    added, start = {}, None
    keep = lambda name, line: True
    if args.base:
        added, start = apei_report.added_lines(root, args.base), apei_report.merge_base(root, args.base)
        if added is None or start is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
        chosen = set(names)
        added = {n: rows for n, rows in added.items() if n in chosen}
        keep = lambda name, line: line in added.get(name, {})
        names = [n for n in names if n in added]

    for name in names:
        suffix = Path(name).suffix.lower()
        language = "python" if suffix == ".py" else LANGUAGES.get(suffix)
        if not language or TEST.search(name) and name not in explicit:
            continue
        text = apei_report.read_text(root / name, 3_000_000)
        if text is None:
            report.skip(name, "binary, unreadable, or larger than 3 MB", incomplete=name in explicit)
            continue
        if len(text) > 20_000 and max(map(len, text[:200_000].splitlines() or [""])) > 5000:
            report.skip(name, "looks like generated or minified code", incomplete=name in explicit)
            continue
        done = check_python(report, name, text, keep) if language == "python" else check_tokens(report, name, text, language, keep)
        report.checked += bool(done)
    if not explicit:
        check_destinations(report, root, names, added, start)
        check_packages(report, root, names, added, start)
        if args.base:
            check_columns(report, root, names, added)
    if added and not report.checked and not report.skipped:
        report.note("The change has no source file with log calls; hosts, packages, and columns were checked.")
        report.checked = len(added)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
