#!/usr/bin/env python3
"""Checks tool definitions the way a model has to read them: names, descriptions, parameters, hints, size.

    audit_tools.py                    every tool in the project (Python, JavaScript, TypeScript, Go, Rust)
    audit_tools.py tools.json         a saved MCP `tools/list` answer or an Anthropic `tools` array
    audit_tools.py - < tools.json     the same from standard input
    audit_tools.py --base main        only tools whose definition this branch touched

Nothing is imported, started, or called. Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = no tool found, or something could not be read.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import strict_schema  # noqa: E402
from code_values import HOLE  # noqa: E402
from read_sdk_tools import UNREAD, from_go, from_rust  # noqa: E402
from read_tools import from_js, from_json, from_python  # noqa: E402

JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
LEFT_OUT = re.compile(r"(?:^|/)(?:tests?|__tests__|specs?|testdata|[\w.-]*fixtures?|__mocks__|mocks?|__snapshots__|e2e|node_modules|vendor|third_party|dist|build|site-packages)/|[._-](?:test|tests|spec|stories|mock|e2e|vitest|d)\.\w+$|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.\w+$|\.min\.js$", re.I)
HINT = re.compile(r"input_?schema|\.tool\b|\btool\(|@tool|_tool\b|registerTool|addTool|ZodTool|types\.Tool|defineTool|createTool", re.I)
NATIVE = {".go": (re.compile(r"\bmcp\.(?:Tool\s*\{|NewTool\s*\()"), from_go), ".rs": (re.compile(r"#\[(?:rmcp::)?tool\s*[(\]]"), from_rust)}
OTHERS = {suffix: (language, re.compile(pattern)) for suffix, language, pattern in UNREAD}
NAME = re.compile(r"[a-zA-Z0-9_-]{1,128}")
MANIFESTS = ("package.json", "pyproject.toml", "setup.py", "requirements.txt")
CHARS_PER_TOKEN = 4  # rough; `messages.count_tokens` gives the real number
CLAUDE_CODE_CUT = 4096

# A verb that nobody uses for reading, and one that sometimes stands for a calculation or a new text.
CHANGES = {"cancel", "refund", "send", "publish", "deploy", "pay", "charge", "transfer", "purchase", "buy", "unsubscribe", "ban", "revoke", "approve", "reject", "disable", "archive", "invite", "upload", "insert", "rename", "email", "tweet", "merge", "post", "order", "book"}
MAY_CHANGE = {"remove", "clear", "reset", "create", "update", "add", "set", "write", "save", "store", "edit", "modify", "move", "close", "submit", "assign", "grant", "install", "enable", "register", "patch", "replace"}
NOUNS = {"order", "book", "post", "email", "charge", "merge", "transfer", "purchase", "archive", "ban", "invite", "approve", "deploy", "tweet"}
NO_CHANGE = re.compile(r"\b(?:does not|doesn't|do not|without|never|no) (?:\w+ ){0,3}(?:chang|modif|writ|sav|stor|persist|creat|send|side effect|delet)|read-only|\b(?:calculat|comput|returns? (?:a |the )?new|preview|dry.run|simulat|draft|generat|suggest|propos|in memory|template|plan\b|url\b)", re.I)
DESTROYS = {"delete", "remove", "drop", "purge", "destroy", "wipe", "truncate", "erase", "uninstall", "revoke", "terminate", "kill", "rm", "clear", "reset", "overwrite"}
REACHES_OUT = {"send", "publish", "post", "pay", "charge", "refund", "transfer", "deploy", "email", "tweet", "purchase", "buy", "order", "book", "merge"}
READS = {"get", "list", "search", "find", "read", "fetch", "query", "describe", "show", "lookup", "count", "view", "browse"}
WARNS = re.compile(r"permanent|irreversibl|cannot be (?:undone|recovered)|can't be undone|destructive|confirm|approval|careful|caution|warning|recover|undo|restor|trash|soft.delet|no-op|dry.run|danger", re.I)
SECRET = re.compile(r"^(?:.*_)?(?:api_?key|access_token|auth_token|bearer_token|refresh_token|secret_key|private_key|client_secret|secret|service_role_key|connection_string)$", re.I)
PASSWORD = re.compile(r"^(?:.*_)?(?:password|passwd|passphrase)$", re.I)
VAGUE = {"id", "ids", "data", "input", "value", "values", "options", "params", "args", "payload", "config", "filter", "filters", "key", "object", "item", "items", "target", "user"}
PROSE_ENUM = re.compile(r"(?:one of|either|must be|options?(?: are)?|allowed(?: values)?|valid values?|possible values?|values)\s*:?\s*[\[(]?\s*((?:[\"'`]\w[\w-]*[\"'`](?:\s*(?:,|\||/|or|and|,\s*or)\s*)?){2,})|[\"'`](\w[\w-]*)[\"'`]\s*(?:\||or)\s*[\"'`](\w[\w-]*)[\"'`]", re.I)
BOUND = re.compile(r"limit|page|cursor|offset|max|first|count|size|top_?k|per_page|after|before|since|until|head|tail|start|num|results", re.I)


def words(name):
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
    return [w for w in re.split(r"[^a-zA-Z0-9]+", name.lower()) if w]


def verb(tool):
    """The first word of the name that says what the tool does; a service prefix comes before it."""
    return next((w for w in words(tool.name)[:3] if w in DESTROYS | REACHES_OUT | READS | {"create", "update", "add", "set", "write", "run", "execute", "start", "stop", "cancel"}), "")


def act(tool):
    """The verb of a name, unless the word is used as a noun, as in `order_list`."""
    found = words(tool.name)
    for index, word in enumerate(found[:3]):
        if word in READS or word in ("is", "has", "can", "check", "validate", "preview", "plan", "estimate", "calculate", "generate"):
            return word
        if word in DESTROYS | CHANGES | MAY_CHANGE and not (word in NOUNS and (index + 1 == len(found) or index or set(found) & (READS | {"status", "history", "details", "info", "summary", "count"}))):
            return word
    return ""


def known(text):
    return isinstance(text, str) and text != HOLE and "\x00" not in text


# ---------------------------------------------------------------- one tool

def judge(tool, add):
    if tool.kind == "builtin":
        return
    describe(tool, add)
    hints(tool, add)
    parameters(tool, add)
    schema(tool, add)


def describe(tool, add):
    text = tool.description
    if text is None or known(text) and not text.strip():
        add("HIGH", "no-description", tool, f"`{tool.name}` has no description. The description is what the model chooses by: say what it does, when to use it and when not, and what it returns.")
    elif known(text) and tool.kind == "mcp" and len(text) > CLAUDE_CODE_CUT:
        add("MEDIUM", "long-description", tool, f"The description of `{tool.name}` has {len(text)} characters. Claude Code cuts it at {CLAUDE_CODE_CUT} when the tool is loaded up front, so the end is lost. Put the decisive part first and shorten it.")


def repeats_the_name(tool):
    extra = {stem(w) for w in words(tool.description) if len(w) > 2} - {stem(w) for w in words(tool.name)} - FILLER - {"new", "current", "existing", "specific", "list", "information", "available", "details"}
    return not extra


def per_file(tools, add):
    """Weaknesses that many tools share become one finding for each file."""
    files = {}
    for tool in tools:
        if tool.kind != "builtin":
            files.setdefault(tool.file, []).append(tool)
    for group in files.values():
        for kind, wrong in (("anthropic", [t for t in group if t.kind == "anthropic" and not NAME.fullmatch(t.name)]), ("", [t for t in group if t.kind != "anthropic" and not NAME.fullmatch(t.name)])):
            if wrong:
                add("HIGH" if kind else "MEDIUM", "bad-name", wrong[0], f"These names do not match `^[a-zA-Z0-9_-]{{1,128}}$`, which the Claude API requires: {listing([t.name[:60] for t in wrong], False)}. " + ("The request fails." if kind else "A client that passes them on unchanged gets a 400."))
        danger = [t for t in group if getattr(t, "silent_danger", False)]
        if danger:
            add("MEDIUM", "silent-danger", danger[0], f"The change is for good, and the description does not say so: {listing([t.name for t in danger], False)}. State what is lost and whether it can be undone, and ask for approval in the code that runs it, not only in the prompt.")
        texts = [t for t in group if known(t.description) and t.description.strip() and "{}" not in t.description]
        thin = [t for t in texts if len(t.description.strip()) < 60 and repeats_the_name(t)]
        short = [t for t in texts if len(t.description.strip()) < 60 and t not in thin]
        if thin:
            add("MEDIUM", "thin-description", thin[0], f"The description says no more than the name for {listing([t.name for t in thin], False)} (\"{apei_report.one_line(thin[0].description, 60)}\"). Add when to use it, what it returns, and its limits.")
        if short:
            add("LOW", "thin-description", short[0], f"Under 60 characters of description: {listing([t.name for t in short], False)}. Anthropic advises three to four sentences: what, when, what it returns, and what it does not do.")
        unclear = [t for t in group if getattr(t, "unclear", None)]
        if unclear:
            first, more = unclear[0], listing([f"{t.name}.{t.unclear[0]}" for t in unclear[1:]], False)
            add("MEDIUM", "undocumented-parameter", first, f"Nothing explains `{first.unclear[0]}` of `{first.name}`, and the name alone can mean several things. Name it for what it holds (`order_id`, not `id`), and say which format it wants and where the value comes from." + (f" The same: {more}." if more else ""), first.properties().get(first.unclear[0]))
        blank = [t for t in group if getattr(t, "silent", 0)]
        if blank:
            add("LOW", "undocumented-parameter", blank[0], f"Most parameters have no description in {listing([t.name for t in blank], False)}.")
        endless = [t for t in group if unbounded(t)]
        if endless:
            add("LOW", "unbounded-result", endless[0], f"No limit, page, or filter for the size of the answer: {listing([t.name for t in endless], False)}. Claude Code stops an MCP answer at 25,000 tokens. Return a bounded first page, and say in the answer how to get the rest.")


def hints(tool, add):
    does, stated = verb(tool), tool.annotations or {}
    if stated.get("unknown"):
        return
    text = tool.description if known(tool.description) else ""
    if does in DESTROYS and does not in ("clear", "reset", "remove"):
        if stated.get("readOnlyHint") is True:
            add("HIGH", "wrong-hint", tool, f"`{tool.name}` says `readOnlyHint: true`, and its name says that it deletes something. A client may run it without asking. Set `readOnlyHint` to false and `destructiveHint` to true.")
        elif stated.get("destructiveHint") is False:
            add("MEDIUM", "wrong-hint", tool, f"`{tool.name}` says `destructiveHint: false`. Keep that only if what it removes can be brought back, and say so in the description.")
    elif stated.get("readOnlyHint") is True and act(tool) in CHANGES | MAY_CHANGE and not NO_CHANGE.search(text):
        certain = act(tool) in CHANGES or act(tool) == "remove" and re.search(r"_?(?:user|member|account|file|record|customer|row|key|role|permission)s?$", "_".join(words(tool.name)))
        add("HIGH" if certain else "MEDIUM", "wrong-hint", tool, f"`{tool.name}` says `readOnlyHint: true`, and `{act(tool)}` in its name says that it changes something. A client may run it without asking. " + ("Set `readOnlyHint` to false." if certain else "If it does, set `readOnlyHint` to false. If it only returns a result, say so in the description."))
    tool.silent_danger = tool.kind != "mcp" and does in DESTROYS - {"clear", "reset", "remove", "kill", "rm", "overwrite"} and bool(text) and not WARNS.search(text)


def parameters(tool, add):
    text = tool.description if known(tool.description) else ""
    if tool.schema is None:
        return
    untyped, undocumented, prose = [], [], []
    for name, value in tool.properties().items():
        if not isinstance(value, dict):
            continue
        plain = "_".join(words(name))
        note = value.get("description")
        about = re.match(r"(?:hide|has|is|show|include|with|use|no|mask|require|allow)_", plain) or value.get("type") in ("boolean", "integer", "number")
        if SECRET.match(plain) and not about:
            add("HIGH", "secret-parameter", tool, f"`{tool.name}` takes `{name}`. The model has to read and write that secret, so it ends up in the conversation, in logs, and in every later request. Let the server read it from its own configuration.", value)
        elif PASSWORD.match(plain) and not about:
            add("MEDIUM", "secret-parameter", tool, f"`{tool.name}` takes `{name}`, so a password passes through the conversation. Let the person enter it outside, or store it on the server.", value)
        kinds = {"type", "enum", "const", "anyOf", "oneOf", "allOf", "$ref", "properties", "items"} & set(value)
        if (not kinds or value.get("untyped")) and not getattr(value, "opened", False):
            untyped.append(name)
        documented = isinstance(note, str) and note.strip() or note == HOLE or re.search(r"(?<!\w)[`'\"]?" + re.escape(name) + r"\b", text)
        if not documented and not getattr(value, "opened", False) and value.get("type") != HOLE:
            undocumented.append(name)
        whole = note if known(note) else ""
        if value.get("type") in ("string", ["string", "null"]) and "enum" not in value and whole and (match := PROSE_ENUM.search(whole)) and not re.search(r"\be\.g|for example|such as|example|like\b|etc", whole, re.I):
            prose.append((name, match.group(0)))
    if untyped:
        add("MEDIUM", "untyped-parameter", tool, f"`{tool.name}`: {listing(untyped)} no type. The model has to guess the format. Give each a type, and an `enum` where the values are known.", tool.properties().get(untyped[0]))
    tool.unclear = [n for n in undocumented if "_".join(words(n)) in VAGUE]
    tool.silent = len(undocumented) if not tool.unclear and len(undocumented) >= 3 and len(undocumented) * 2 > len(tool.properties()) else 0
    for name, found in prose[:2]:
        add("MEDIUM", "enum-in-prose", tool, f"`{tool.name}`: the allowed values of `{name}` stand only in the text (\"{apei_report.one_line(found, 60)}\"). Declare them as an `enum`, so that a wrong value cannot be sent.", tool.properties().get(name))


def unbounded(tool):
    text = tool.description if known(tool.description) else ""
    return (verb(tool) in ("list", "search", "query", "find") and tool.kind != "other" and tool.schema is not None and not getattr(tool.schema, "opened", False)
            and not any(BOUND.search(n) for n in tool.properties()) and not BOUND.search(text))


def depth(value, level=0):
    if not isinstance(value, dict) or level > 30:
        return level
    below = [depth(v, level + 1) for v in (value.get("properties") or {}).values() if isinstance(v, dict)] if isinstance(value.get("properties"), dict) else []
    if isinstance(value.get("items"), dict):
        below.append(depth(value["items"], level))
    return max(below, default=level)


def schema(tool, add):
    data = tool.schema
    if not isinstance(data, dict):
        return
    kind = data.get("type")
    if tool.kind in ("anthropic", "mcp") and kind != "object" and kind != HOLE and not getattr(data, "opened", False):
        add("HIGH" if data else "MEDIUM", "schema-not-object", tool, f"The input schema of `{tool.name}` has {'the type `' + str(kind) + '`' if kind else 'no `type`'}, and it has to be `object`.")
        return
    missing = [n for n in tool.required() if known(n) and n not in tool.properties() and HOLE not in tool.properties()]
    if missing and not getattr(data, "opened", False) and not any(k in data for k in ("$ref", "allOf", "anyOf", "oneOf")) and data.get("additionalProperties") is not True:
        add("HIGH", "required-mismatch", tool, f"`{tool.name}` requires {', '.join(f'`{n}`' for n in missing[:4])}, which {'is' if len(missing) == 1 else 'are'} not in `properties`. The model is told to send a value that nothing describes.")
    levels = depth(data)
    if levels > 4:
        add("LOW", "deep-schema", tool, f"The input of `{tool.name}` is nested {levels} levels deep. Flat parameters are filled in more reliably; move the deep part to a second tool or a file.")
    if tool.extra.get("strict") is True:
        for _, line, text, fix in strict_schema.problems(data, True)[:3]:
            spot = type("Spot", (dict,), {"line": line})()
            add("HIGH", "strict-schema", tool, f"`{tool.name}` has `strict: true`, and {text}: 400. {fix}", spot)
        if any(str(c).startswith("code_execution") for c in tool.extra.get("allowed_callers") or []):
            add("HIGH", "strict-schema", tool, f"`{tool.name}` has `strict: true` and a code execution caller, which returns 400. Drop one of them.")


# ---------------------------------------------------------------- the list

FILLER = {"the", "a", "an", "of", "for", "to", "in", "and", "or", "by", "with", "from", "on", "all", "one", "single", "tool", "this", "use", "it", "is", "that", "given", "specified"}
SAME = {"fetch": "get", "retrieve": "get", "read": "get", "show": "get", "view": "get", "describe": "get", "lookup": "get", "find": "search", "query": "search", "remove": "delete", "make": "create", "add": "create", "new": "create", "save": "create", "store": "create", "edit": "update", "modify": "update", "change": "update", "execute": "run"}


def stem(word):
    word = SAME.get(word, word)
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def overlap(tools, add):
    """Pairs that a model can hardly tell apart."""
    seen = []
    for tool in tools:
        if tool.kind == "builtin":
            continue
        name = frozenset(stem(w) for w in words(tool.name)) - FILLER
        text = frozenset(stem(w) for w in words(tool.description)) - FILLER if known(tool.description) else frozenset()
        for other, other_name, other_text in seen:
            if tool.file != other.file and tool.kind != "mcp":
                continue
            same_text = len(text & other_text) / len(text | other_text) if text and other_text else 0
            if tool.name == other.name:
                break
            if same_text >= 0.9 and len(text) >= 4 and not opposite(tool, other):
                add("MEDIUM", "same-description", tool, f"`{tool.name}` and `{other.name}` have almost the same description. Say in each when to use this one and not the other, or merge them.")
                break
            if name == other_name and len(name) >= 2 and not opposite(tool, other) and not only_plural(tool, other):
                add("MEDIUM", "similar-names", tool, f"`{tool.name}` and `{other.name}` differ only in words that mean the same. Merge them, or name the difference.")
                break
        seen.append((tool, name, text))


def only_plural(one, two):
    """get_session and get_sessions: one and many, a common pair."""
    singular = lambda tool: [w.rstrip("s") for w in words(tool.name)]
    return singular(one) == singular(two)


def opposite(one, two):
    a, b = set(words(one.name)), set(words(two.name))
    return bool((a ^ b) and {"create", "update", "delete", "add", "remove", "start", "stop", "enable", "disable", "open", "close", "up", "down", "left", "right"} & {stem(w) for w in a ^ b} and stem_set(a) != stem_set(b))


def stem_set(items):
    return {stem(w) for w in items}


def whole_list(label, tools, add, report):
    names = {}
    for tool in tools:
        if tool.name in names and (label == "json" or tool.registered and names[tool.name].registered and tool.file == names[tool.name].file) and tool.line != names[tool.name].line:
            add("HIGH", "duplicate-name", tool, f"Two tools are called `{tool.name}` (the other is in line {names[tool.name].line}). The API wants unique names, and the model cannot choose between them.")
        names.setdefault(tool.name, tool)
    overlap(tools, add)
    per_file(tools, add)
    deferred = [t for t in tools if t.extra.get("defer_loading") is True]
    size = sum(t.size() for t in tools if t not in deferred) // CHARS_PER_TOKEN
    real = [t for t in tools if t.kind != "builtin"]
    if label == "json" and real and len(deferred) == len(tools):
        add("HIGH", "all-deferred", tools[0], "Every tool has `defer_loading`: 400. Keep the search tool and the three to five tools used most often loaded.")
    for tool in deferred:
        if tool.extra.get("cache_control"):
            add("HIGH", "all-deferred", tool, f"`{tool.name}` has both `defer_loading` and `cache_control`: 400. Put the marker on a tool that is always loaded.")
    one_place = label == "json" or len({t.file for t in tools}) == 1  # tools of several files may never be loaded together
    loaded = len(tools) - len(deferred) if one_place else 0
    if loaded > 30 and tools[0].kind != "mcp":
        add("MEDIUM", "too-many-tools", tools[0], f"{loaded} tools are loaded at once, about {size:,} tokens in every request. Anthropic reports that the choice gets worse beyond 30 to 50. Merge related ones, or set `defer_loading` and add a tool search tool.")
    elif loaded >= 10 and tools[0].kind == "anthropic":
        add("LOW", "too-many-tools", tools[0], f"{loaded} tools are loaded at once, about {size:,} tokens in every request. From 10 on, tool search with `defer_loading` can pay off.")
    if tools[0].kind == "mcp" and len(real) >= 3 and all(t.annotations is None for t in real):
        risky = [t.name for t in real if verb(t) in DESTROYS | REACHES_OUT]
        reading = sum(verb(t) in READS for t in real)
        add("MEDIUM" if risky else "LOW", "no-hints", tools[0], f"None of the {len(real)} tools has annotations, so a client has to treat all of them as able to destroy data. Set `readOnlyHint: true` on the {reading} that only read" + (f", and `destructiveHint: true` on {listing(risky, False)}." if risky else "."))
    strict = [t for t in tools if t.extra.get("strict") is True and isinstance(t.schema, dict)]
    totals = [sum(column) for column in zip(*(strict_schema.counts(t.schema) for t in strict))] if strict else [0, 0]
    if len(strict) > 20 or totals[0] > 24 or totals[1] > 16:
        add("MEDIUM", "strict-limits", strict[0], f"{len(strict)} strict tools with {totals[0]} optional and {totals[1]} union-typed parameters. Claude 5.5 and earlier allow 20, 24, and 16 in one request, and answer 400 beyond that. Make parameters required, or drop `strict` where the format does not matter.")
    biggest = sorted(real, key=lambda t: -t.size())[:3]
    report.note(f"{tools[0].file.rsplit('/', 1)[0] + '/' if label != 'json' and '/' in tools[0].file and len({t.file for t in tools}) > 1 else tools[0].file}: {len(tools)} tools, about {size:,} tokens" + (f" loaded, {len(deferred)} deferred" if deferred else "") + ". Largest: " + ", ".join(f"{t.name} {t.size() // CHARS_PER_TOKEN}" for t in biggest))


def listing(names, verb=True):
    text = ", ".join(f"`{n}`" for n in names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return f"{text} {'has' if len(names) == 1 else 'have'}" if verb else text


# ---------------------------------------------------------------- files

def manifest_folder(root, name, cache):
    """The closest folder with a manifest: tools below it belong to one server or agent."""
    folder = name.rsplit("/", 1)[0] if "/" in name else ""
    if folder not in cache:
        current = folder
        while current and not any((root / current / m).is_file() for m in MANIFESTS):
            current = current.rsplit("/", 1)[0] if "/" in current else ""
        cache[folder] = current
    return cache[folder]


def main():
    parser = argparse.ArgumentParser(description="Checks tool definitions for agents: names, descriptions, parameters, hints, and size.")
    parser.add_argument("paths", nargs="*", default=["."], help="folders, source files, saved tool lists, or - for standard input")
    parser.add_argument("--base", metavar="REF", help="only tools whose definition changed since the branch left REF")
    parser.add_argument("--tests", action="store_true", help="read tests and fixtures too")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("tool-audit", "tool")
    exclude = re.compile(args.exclude) if args.exclude else None
    given = [Path(p) for p in args.paths if p != "-"]
    for path in given:
        if not path.exists():
            report.skip(path, "does not exist")
    given = [p for p in given if p.exists()]
    root = given[0] if len(given) == 1 and given[0].is_dir() else Path(".")
    names, explicit, texts, foreign = [], set(), {}, {}
    if "-" in args.paths:
        texts["<stdin>.json"] = sys.stdin.read()
        explicit.add("<stdin>.json")
    for path in given:
        if path.is_dir():
            prefix = "" if path == root else path.as_posix().rstrip("/") + "/"
            names += [prefix + n for n in apei_report.walk(path)]
        else:
            names.append(path.as_posix())
            explicit.add(path.as_posix())
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.base, "git cannot compare with this base")
            return report.finish(args)
    for name in dict.fromkeys(names):
        suffix = Path(name).suffix.lower()
        if suffix != ".py" and suffix not in JS and suffix != ".json" and suffix not in NATIVE and suffix not in OTHERS or exclude and exclude.search(name) or LEFT_OUT.search(name) and name not in explicit and not args.tests:
            continue
        text = apei_report.read_text(root / name, 20_000_000 if name in explicit else 1_500_000)
        if text is None:
            if name in explicit:
                report.skip(name, "binary, too large, or unreadable")
        elif suffix in OTHERS:
            if OTHERS[suffix][1].search(text) and (added is None or name in added):
                foreign.setdefault(OTHERS[suffix][0], []).append(name)
        elif suffix in NATIVE:
            if NATIVE[suffix][0].search(text):
                texts[name] = text
        elif name in explicit or (re.search(r'"input_?[sS]chema"\s*:', text) if suffix == ".json" else HINT.search(text)):
            texts[name] = text
    for language, held in foreign.items():
        report.skip(held[0], f"defines tools in {language}, which is not read" + (f" ({len(held)} files)" if len(held) > 1 else "") + ". Save the `tools/list` answer of the server, and check that file.")
    groups, cache = {}, {}
    for name, text in texts.items():
        suffix = Path(name).suffix.lower()
        try:
            if suffix == ".json":
                for number, tools in enumerate(from_json(json.loads(text), text, name)):
                    groups[("json", name, number)] = tools
            else:
                tools = from_python(text, name) if suffix == ".py" else NATIVE[suffix][1](text, name) if suffix in NATIVE else from_js(text, suffix, name)
                for tool in tools:
                    groups.setdefault((manifest_folder(root, name, cache), "mcp" if tool.kind == "mcp" else "own"), []).append(tool)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
            if name not in explicit and "anthropic" not in text and "mcp" not in text.lower():
                continue
            report.skip(name, f"cannot be parsed ({type(error).__name__}{', line ' + str(error.lineno) if getattr(error, 'lineno', None) else ''})", incomplete=name in explicit or suffix != ".json")
    for key, tools in groups.items():  # one definition that is registered in two places
        groups[key] = list({(t.file, t.line, t.name): t for t in tools}.values()) if key[0] != "json" else tools
    seen = set()
    for key in [k for k in groups if k[0] == "json"]:  # the same list saved again, as in a request log
        mark = json.dumps([[t.name, t.description, t.schema] for t in groups[key]], sort_keys=True, default=str)
        if mark in seen:
            del groups[key]
        seen.add(mark)
    rows = {name: text.split("\n") for name, text in texts.items()}
    unread = 0
    for key, tools in groups.items():
        last = {}
        for tool in sorted(tools, key=lambda t: (t.file, t.line)):
            last.setdefault(tool.file, []).append(tool.line)

        def add(severity, rule, tool, message, part=None):
            line = getattr(part, "line", 0) or tool.line
            if added is not None:
                after = next((n for n in last[tool.file] if n > tool.line), tool.line + 40)
                after = tool.end + 1 if tool.end else after
                if not any(tool.start <= n < after for n in added.get(tool.file, {})):
                    return
            shown = rows[tool.file][line - 1].strip() if 0 < line <= len(rows[tool.file]) and len(rows[tool.file][line - 1]) < 400 else ""
            report.add(severity, rule, tool.file, line, message, shown, allow_in=rows[tool.file] if key[0] != "json" else None)

        for tool in tools:
            report.checked += 1
            unread += tool.kind != "builtin" and (tool.schema is None or getattr(tool.schema, "opened", False))
            judge(tool, add)
        whole_list(key[0], tools, add, report)
    if unread:
        report.note(f"The parameters of {unread} tool(s) are built elsewhere and were read only in part. Save the server's `tools/list` answer and check that file for the full picture.")
    if report.checked:
        report.note("Token numbers are estimates at 4 characters per token. `messages.count_tokens` gives the real ones.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
