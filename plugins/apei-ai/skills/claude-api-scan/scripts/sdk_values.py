"""Finds Messages requests in Rust, Go, Java, Kotlin, C#, Ruby, and PHP, and in JSON bodies of shell scripts.

Each language of the official SDKs writes a request in its own way: a builder, a struct, named arguments, a hash.
This module gives all of them the shape of the JSON body, with the field names of the API, as `Val` objects.
It is not a compiler. A value that it cannot follow is `unknown`, never a guess.

    source = read_source(text, "go")
    for found in source.requests: found.params, found.line, found.end, found.kind, found.typed, found.streaming
    for text, line, label in source.strings: a model ID, written as text or as a constant of an SDK
"""

import re
from collections import namedtuple

from apei_code import tokenize
from code_values import Val, read_js

Found = namedtuple("Found", "params line end kind typed streaming")  # typed: a parameter type or a method of an SDK
LANGUAGES = {".rs": "rust", ".go": "go", ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".cs": "csharp", ".rb": "ruby", ".rake": "ruby", ".php": "php"}
SHELL = {".sh", ".bash", ".zsh", ".http"}
DEPTH = 24

PARAMS = re.compile(r"(?:Beta)?Message(?:BatchNewParamsRequest|Create|New|CountTokens|Stream)?Params(?:NonStreaming|Streaming|Base)?|(?:Beta)?BatchCreateRequestParams")
NOT_OURS = re.compile(r"openai|chat_?completion|gemini|mistral|cohere", re.I)
CONSTANT = re.compile(r"(?:Model)?(?:Claude|CLAUDE)_?(?:Fable|Mythos|Opus|Sonnet|Haiku|Instant|FABLE|MYTHOS|OPUS|SONNET|HAIKU|INSTANT|_?\d)\w*")
LITERAL_ID = re.compile(r"(?:[\w.:/-]*[/.:])?claude-(?:instant|\d|opus|sonnet|haiku|fable|mythos)[\w.@:\[\]-]*")
KEEPS = set("""into to_string to_owned clone as_str build freeze to_s to_sym toString unwrap expect or_unset or_null as_ref orElseThrow toLong toInt toDouble
trim strip trimIndent trimMargin stripIndent dup to_vec into_iter iter collect asString copied cloned""".split())
WRAPS = set("Float Int Int64 Float64 String Bool Opt NewOpt Ptr Some Ok Box Arc Cow Model of from from_str from_static valueOf ofNullable F Raw Value parse to_value JsonValue".split())
LISTS = {"List.of", "Arrays.asList", "listOf", "ImmutableList.of", "mutableListOf", "arrayListOf", "Vec::from", "List::of", "array"}
MAPS = {"Map.of", "mapOf", "hashMapOf", "mutableMapOf", "ImmutableMap.of", "linkedMapOf"}
ENUMS = (("effort", re.compile(r"(xhigh|x_high|high|medium|low|max)$", re.I)), ("speed", re.compile(r"(fast|standard)$", re.I)), ("display", re.compile(r"(titles|updates|omitted|summarized)$", re.I)), ("role", re.compile(r"(user|assistant|system)$", re.I)), ("status", re.compile(r"(running|completed|failed)$", re.I)))
OPEN, CLOSE = {"(": ")", "[": "]", "{": "}"}, {")", "]", "}"}
JOINS = {".", "::", "->", "?.", "?->", "&."}


def snake(name):
    """maxTokens, MaxTokens, and max_tokens are one field. `MCPServers` is mcp_servers."""
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name.strip(":$@"))
    return re.sub(r"([a-z\d])([A-Z])", r"\1_\2", name).lower().strip("_")


def constant_id(name):
    """`ModelClaudeOpus4_6`, `CLAUDE_OPUS_4_6`, and `Claude3_7SonnetLatest` as model IDs, or an empty string."""
    if not CONSTANT.fullmatch(name):
        return ""
    name = re.sub(r"^Model", "", name)
    name = re.sub(r"(?<=[a-z])(?=[A-Z\d])|(?<=\d)(?=[A-Z])", "-", name) if not name.isupper() else name
    text = re.sub(r"[-_]+", "-", name).lower().strip("-")
    text = re.sub(r"^claude-(2|instant-1)-(\d)$", r"claude-\1.\2", text)
    text = re.sub(r"^claude-([45])-?(\d?)-(opus|sonnet|haiku)$", lambda m: "-".join(filter(None, ("claude", m[3], m[1], m[2]))), text)  # `Claude45Sonnet` of an unofficial SDK
    return re.sub(r"-v1$", "", text)


def beta_id(name):
    """`AnthropicBetaMCPClient2025_11_20` and `MCP_CLIENT_2025_11_20` as the text of the header, or an empty string."""
    match = re.fullmatch(r"(?:AnthropicBeta)?([A-Z]\w*?)_?(20\d\d_\d\d_\d\d)", name)
    return re.sub(r"_+", "-", f"{snake(match.group(1))}-{match.group(2)}") if match else ""


def dated_tool(name):
    """`WebSearchTool20260318` and `BetaToolComputerUse20250124Param` as the `type` of a tool, or an empty string."""
    match = re.fullmatch(r"(?:Beta)?(Tool)?([A-Z]\w*?)(?:Tool)?(20\d{6})(?:Param)?", name)
    if not match:
        return ""
    word = snake(match.group(2))
    return f"{ {'computer_use': 'computer', 'text_editor': 'text_editor'}.get(word, word)}_{match.group(3)}"


class Source:
    """One file. `requests` and `strings` are complete after the constructor."""

    def __init__(self, text, language):
        self.language, self.text = language, text
        self.tokens = [t for t in tokenize(text, language) if t.text != ""]
        self.match, self.around = {}, []
        stack = []
        for i, token in enumerate(self.tokens):
            self.around.append(stack[-1] if stack else -1)
            if token.kind == "op" and token.text in OPEN:
                stack.append(i)
            elif token.kind == "op" and token.text in CLOSE and stack:
                self.match[stack.pop()] = i
        self.names, self.active, self.memo = {}, set(), {}
        self.definitions()
        self.requests, self.strings, self.covered, self.on_line = [], [], bytearray(len(self.tokens) + 1), {}
        self.find_typed()
        self.find_calls()
        self.find_bodies()
        self.find_ids()

    # ------------------------------------------------------------ small helpers

    def is_op(self, i, *texts):
        return 0 <= i < len(self.tokens) and self.tokens[i].kind == "op" and self.tokens[i].text in texts

    def is_name(self, i):
        return 0 <= i < len(self.tokens) and self.tokens[i].kind == "name"

    def last_line(self, i):
        i = min(i, len(self.tokens) - 1)
        return self.tokens[i].line + self.tokens[i].text.count("\n")

    def parts(self, start, end):
        """(start, end) of the pieces between commas of one level. Ruby hashes and Kotlin blocks may use new lines."""
        result, i, begin = [], start, start
        while i < end:
            if i in self.match:
                i = self.match[i]
            elif self.is_op(i, ","):
                if i > begin:
                    result.append((begin, i))
                begin = i + 1
            i += 1
        if end > begin:
            result.append((begin, end))
        return result

    def initializer(self, brace):
        """C#: is this the brace of `new Type { A = b }`, and not a block of statements?"""
        i = brace - 1
        if self.is_op(i, ")"):
            i = next((a for a, b in self.match.items() if b == i), i) - 1
        while i > 0 and (self.is_name(i) and self.tokens[i].text != "new" or self.is_op(i, ".", "<", ">", "[", "]", "?")):
            i -= 1
        return self.is_name(i) and self.tokens[i].text in ("new", "with")

    def definitions(self):
        """name -> [(start, end)] of the values given to it. A named argument is no definition."""
        t = self.tokens
        for i, token in enumerate(t):
            if token.kind != "op" or token.text not in ("=", ":=") or not i:
                continue
            outer = self.around[i]
            if outer >= 0 and (t[outer].text != "{" and not (self.language == "go" and t[outer].text == "(" and self.is_name(outer - 1) and t[outer - 1].text in ("const", "var")) or self.language == "csharp" and self.initializer(outer)):
                continue
            name, j = None, i - 1
            if self.is_name(j):
                name = t[j].text
                before = t[j - 1] if j else None
                if self.language == "go" and before is not None and before.kind == "name" and before.line == t[j].line and before.text not in ("const", "var"):
                    name = before.text  # const model string = "..."
                elif before is not None and (before.text in JOINS or before.text == "," or before.text in ("==", "!")):
                    name = None
            if self.language in ("rust", "kotlin"):  # let model: &str = "...", let tools: [ToolUnion; 2] = ...
                begin = next((k for k in range(i - 1, max(-1, i - 16), -1) if self.is_name(k) and t[k].text in ("let", "const", "static", "val", "var")), None)
                if begin is not None:
                    begin += self.is_name(begin + 1) and t[begin + 1].text == "mut"
                    name = t[begin + 1].text if self.is_op(begin + 2, ":", "=") else name
            if name:
                self.names.setdefault(name.lstrip("$@"), []).append((i + 1, self.statement_end(i + 1)))

    def statement_end(self, start):
        i, t = start, self.tokens
        lines_end = self.language in ("go", "ruby", "kotlin")
        while i < len(t):
            if t[i].kind == "op" and (t[i].text in (";", ",") or t[i].text in CLOSE):
                return i
            if i > start and lines_end and t[i].line > self.last_line(i - 1) and not (t[i].text in JOINS or t[i].text in ("?", ":", "||", "&&", "+", "?:") or t[i - 1].text in ("=", "+", "||", "&&", ".", ",", "?:", "??")):
                return i
            i = self.match.get(i, i) + 1
        return i

    # ------------------------------------------------------------ literals

    def string(self, i):
        token = self.tokens[i]
        raw = token.text
        head = re.match(r"[A-Za-z$@]*#*", raw).group()
        body = raw[len(head):]
        mark = '"""' if body.startswith('"""') else body[:1]
        tail = mark + "#" * head.count("#")
        inside = body[len(mark):-len(tail)] if body.endswith(tail) and len(body) >= len(mark) + len(tail) else body[len(mark):]
        holes = {"ruby": r"#\{([^}]*)\}" if mark == '"' else None, "php": r"\{?\$(\w+)[^\s\"']*" if mark == '"' else None, "kotlin": r"\$\{?(\w+)\}?", "csharp": r"\{([^{}]*)\}" if "$" in head else None}.get(self.language)
        inner = tuple(re.findall(holes, inside)) if holes else ()
        if inner:
            return Val("template", re.sub(holes, "{}", inside), token.line, inner=inner)
        if mark != "`" and "r" not in head and "@" not in head and "\\" in inside:
            inside = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), inside, flags=re.S)
        return Val("str", inside, token.line)

    @staticmethod
    def number(token):
        text = re.sub(r"(?<=[\d.])_?(?:[LlFfDdMmUu]+|[iuf](?:8|16|32|64|128|size))$", "", token.text).replace("_", "")
        try:
            return Val("num", float(text) if re.search(r"[.eE]", text) and not text.startswith("0x") else int(text, 0), token.line)
        except ValueError:
            return Val("unknown", line=token.line)

    # ------------------------------------------------------------ expressions

    def value(self, start, end, depth=0, raw=False):
        """The value of the tokens start..end. `raw` keeps the keys as they are written, for JSON schemas."""
        line = self.tokens[start].line if start < len(self.tokens) else 0
        if depth > DEPTH or start >= end:
            return Val("unknown", line=line)
        key = (start, end, raw)
        if key in self.memo:
            return self.memo[key]
        if key in self.active:
            return Val("unknown", line=line)
        self.active.add(key)
        try:
            result = self.read(start, end, depth + 1, raw)
        finally:
            self.active.discard(key)
        self.memo[key] = result
        return result

    def read(self, start, end, depth, raw):
        t = self.tokens
        while start < end and (self.is_op(start, "&", "*", "**", "&&") or self.is_name(start) and t[start].text in ("await", "mut", "return", "move", "ref")):
            start += 1
        if start >= end:
            return Val("unknown")
        line = t[start].line
        split = self.top_level(start, end, ("??", "||", "?:"))
        if split:
            return Val("choice", [self.value(start, split, depth, raw).copy(sure=False), self.value(split + 1, end, depth, raw).copy(sure=False)], line)
        question = self.top_level(start, end, ("?",)) if self.language != "rust" else None
        if question and question + 1 < end:
            colon = self.top_level(question + 1, end, (":",))
            if colon:
                return Val("choice", [self.value(question + 1, colon, depth, raw).copy(sure=False), self.value(colon + 1, end, depth, raw).copy(sure=False)], line)
        if self.is_name(start) and t[start].text == "if":
            return Val("unknown", line=line)
        found, at = self.chain(start, end, depth, raw)
        while at < end and (self.is_op(at, "?", "!", "!!") or self.is_name(at) and t[at].text in ("await",)):
            at += 1
        if at < end and self.is_name(at) and t[at].text == "as":
            at = end
        return found if at >= end else Val("unknown", line=line, code=self.text[t[start].start:t[end - 1].start + len(t[end - 1].text)][:200])

    def top_level(self, start, end, texts):
        i = start
        while i < end:
            if i in self.match:
                i = self.match[i]
            elif i > start and self.is_op(i, *texts):
                return i
            i += 1
        return None

    def generics(self, i, end):
        """The index behind `<...>` when that is a list of types, else `i`."""
        if not self.is_op(i, "<"):
            return i
        depth = 0
        for j in range(i, min(end, i + 40)):
            token = self.tokens[j]
            if token.kind == "op":
                depth += {"<": 1, ">": -1, ">>": -2}.get(token.text, 0)
                if depth <= 0 and token.text in (">", ">>"):
                    return j + 1
                if token.text in (";", "{", "}", "&&", "||", "=="):
                    return i
        return i

    def chain(self, i, end, depth, raw):
        """Reads one operand with everything that hangs on it: (value, index behind it)."""
        t, lang = self.tokens, self.language
        token, held, path, made = t[i], None, [], False
        line = token.line
        if token.kind == "string":
            held, i = self.string(i), i + 1
        elif token.kind == "number":
            held, i = self.number(token), i + 1
        elif self.is_op(i, "-") and i + 1 < end and t[i + 1].kind == "number":
            held, i = self.number(t[i + 1]), i + 2
            held = held.copy(value=-held.value) if held.kind == "num" else held
        elif self.is_op(i, ":") and lang == "ruby" and i + 1 < end:
            held, i = self.string(i + 1) if t[i + 1].kind == "string" else Val("str", t[i + 1].text, line), i + 2
        elif self.is_op(i, "[") and i in self.match:
            close = self.match[i]
            brace = next((k for k in range(close + 1, min(end, close + 12)) if self.is_op(k, "{")), None) if lang == "go" and not self.is_op(close + 1, ".", ",") else None
            while brace is not None and brace + 1 < end and self.is_op(brace + 1, "}") and self.is_op(brace + 2, "{"):  # []interface{}{...}
                brace += 2
            if brace is not None and brace in self.match:
                held, i = self.group(brace, depth, raw, listed=True), self.match[brace] + 1
            else:
                held, i = self.group(i, depth, raw), close + 1
        elif self.is_op(i, "{") and i in self.match:
            held, i = self.group(i, depth, raw), self.match[i] + 1
        elif self.is_op(i, "(") and i in self.match:
            close = self.match[i]
            if close + 1 < end and (t[close + 1].kind in ("string", "number", "name") or self.is_op(close + 1, "[")) and all(x.kind == "name" or x.text in (".", "?", "[", "]") for x in t[i + 1:close]):
                return self.chain(close + 1, end, depth, raw)  # a cast
            held, i = self.value(i + 1, close, depth, raw), close + 1
        elif token.kind == "name":
            if token.text == "new" and i + 1 < end:
                made, i = True, i + 1
                if self.is_op(i, "["):  # new[] { ... }
                    i = self.match.get(i, i) + 1
                    if self.is_op(i, "{") and i in self.match:
                        return self.group(i, depth, raw, listed=True), self.match[i] + 1
                if self.is_op(i, "("):  # new() { ... }, new(value)
                    given = self.parts(i + 1, self.match.get(i, i + 1))
                    held, i = self.value(*given[0], depth, raw) if len(given) == 1 and self.key(*given[0])[0] is None else Val("dict", {}, line), self.match.get(i, i) + 1
            if held is None and self.is_name(i):
                word = t[i].text
                if word in ("true", "false", "True", "False"):
                    held, i = Val("bool", word.lower() == "true", line), i + 1
                elif word in ("nil", "null", "None", "NULL"):
                    held, i = Val("null", None, line), i + 1
                elif word == "map" and self.is_op(i + 1, "["):
                    brace = next((k for k in range(self.match.get(i + 1, i + 1), min(end, i + 14)) if self.is_op(k, "{") and not self.is_op(k + 1, "}")), None)
                    if brace is None or brace not in self.match:
                        return Val("dict", {}, line, opened=True), end
                    held, i = self.group(brace, depth, raw), self.match[brace] + 1
                elif self.is_op(i + 1, "!") and i + 2 in self.match and lang == "rust":
                    held = self.group(i + 2, depth, raw or word == "json", listed=word == "vec", text=word == "json") if word in ("vec", "json") else Val("unknown", line=line)
                    i = self.match[i + 2] + 1
                else:
                    path, i = [word], i + 1
            elif held is None:
                return Val("unknown", line=line), i
        else:
            return Val("unknown", line=line), i + 1
        while i < end:
            if self.is_op(i, *JOINS) and i + 1 < end:
                if self.is_op(i + 1, "<"):  # collect::<Vec<_>>()
                    i = self.generics(i + 1, end)
                    continue
                if not self.is_name(i + 1):
                    break
                word, after = t[i + 1].text, self.generics(i + 2, end)
                if word in ("await", "class"):
                    i += 2
                elif self.is_op(after, "(") and after in self.match and (after == i + 2 or t[after].text == "("):
                    held, path = (self.method(held, word, after, depth, raw), []) if held is not None else self.call(path, word, after, depth, raw, line)
                    i = self.match[after] + 1
                elif held is None:
                    path, i = [*path, word], i + 2
                else:
                    inner = held.get(snake(word))
                    held, i = inner if inner is not None else Val("unknown", line=line), i + 2
                continue
            if self.is_op(i, "(") and i in self.match and (path or made):
                if held is None:
                    held, path = self.construct(path[-1], i, depth, raw, line) if made or lang in ("kotlin", "php") and path[-1][:1].isupper() else self.call(path[:-1], path[-1], i, depth, raw, line)[0], []
                i = self.match[i] + 1
                continue
            if self.is_op(i, "{") and i in self.match and (made or path and lang in ("rust", "go") and path[-1].lstrip("_")[:1].isupper()):
                name = path[-1] if path else ""
                fields = self.group(i, depth, raw, typed=True)
                base = held if held is not None and held.kind == "dict" else self.shape(name, line)
                if re.search(r"InputSchema(?:Param)?$", name):
                    held = Val("unknown", line=line)  # the SDK adds the type, so it does not show the whole schema
                elif fields.kind == "dict":  # Go: ToolChoiceUnionParam{OfAny: &ToolChoiceAnyParam{}} is what its only field holds
                    held = Val("dict", {**base.value, **fields.value}, line, opened=fields.opened or base.opened and base is held)
                else:
                    held = fields if fields.value else base
                held.code, path, i = name, [], self.match[i] + 1
                continue
            after = self.generics(i, end) if path else i
            if after > i and (after >= end or t[after].text in ("(", "{", "[", ".", "::")):
                i = after
                continue
            if self.is_op(i, "[") and i in self.match and (path or held is not None):
                if made and self.is_op(self.match[i] + 1, "{"):  # new string[] { ... }
                    brace = self.match[i] + 1
                    return self.group(brace, depth, raw, listed=True), self.match.get(brace, brace) + 1
                held, path, i = Val("unknown", line=line), [], self.match[i] + 1
                continue
            break
        if held is None:
            held = self.resolve(path, depth, raw, line)
        return held, i

    def group(self, i, depth, raw, listed=False, typed=False, text=False):
        """The content of a pair of brackets: a dict when its entries have keys, else a list."""
        t, line = self.tokens, self.tokens[i].line
        items, entries, opened, keyed = [], {}, False, False
        parts = self.parts(i + 1, self.match.get(i, i + 1))
        for a, b in parts:
            if self.is_op(a, "**", "...", ".."):
                if self.is_op(a, "..") and self.language == "rust":
                    keyed = True  # ..Default::default() fills in nothing that is sent
                    continue
                spread = self.value(a + 1, b, depth, raw)
                keyed = keyed or spread.kind == "dict"
                entries.update(spread.value if spread.kind == "dict" else {})
                opened = opened or spread.kind != "dict" or spread.opened
                continue
            if self.is_op(a, "[") and self.is_op(self.match.get(a, a) + 1, "="):  # ["model"] = "..."
                key, start = self.value(a + 1, self.match[a], depth).text(), self.match[a] + 2
            elif self.is_op(a, "{") and self.language == "csharp" and len(pair := self.parts(a + 1, self.match.get(a, a + 1))) == 2 and t[pair[0][0]].kind == "string" and not listed:
                key, start, b = self.value(*pair[0], depth).text(), pair[1][0], pair[1][1]  # { "model", "..." }
            else:
                key, start = self.key(a, b)
            if key is None and self.language == "rust" and typed and b - a == 1 and self.is_name(a):
                key, start = t[a].text, a  # Request { model, max_tokens: 100 }
            if key is None or listed and not typed and key is None:
                items.append(self.value(a, b, depth, raw))
                continue
            keyed = True
            name = key if raw or text else snake(key) if re.fullmatch(r"[$:@]?\w+", key) else key
            below = raw or name in ("input_schema", "schema", "parameters", "metadata")
            entries[name] = self.value(start, b, depth, below) if start < b else self.resolve([key], depth, raw, line)
        if self.language == "go" and len(entries) == 1 and not items and next(iter(entries)).startswith("of_"):
            return next(iter(entries.values()))
        if keyed or not items and not listed and self.tokens[i].text == "{":
            return Val("dict", entries, line, opened=opened or bool(items))
        return Val("list", items, line, opened=opened)

    def key(self, a, b):
        """(name, where its value starts) for `k: v`, `"k" => v`, `K = v`, `"k" to v`, or (None, a)."""
        t = self.tokens
        start = a + 1 if self.is_op(a, ":") and self.language == "ruby" else a
        if start >= b or t[start].kind not in ("name", "string"):
            return None, a
        name = t[start].text if t[start].kind == "name" else self.string(start).text()
        after = start + 1
        if after < b and (self.is_op(after, ":", "=>", "=") or self.language == "kotlin" and self.is_name(after) and t[after].text == "to"):
            if self.is_op(after, "=") and self.language in ("rust", "go", "php"):
                return None, a
            return name, after + 1
        return None, a

    def arguments(self, i, depth, raw=False):
        """(positional values, named values) of a call. Kotlin and C# name some, Ruby passes a hash."""
        positional, named, opened = [], {}, False
        for a, b in self.parts(i + 1, self.match.get(i, i + 1)):
            key, start = self.key(a, b)
            if self.is_op(a, "**", "..."):
                held = self.value(a + 1, b, depth, raw)
                named.update(held.value if held.kind == "dict" else {})
                opened = opened or held.kind != "dict" or held.opened
            elif key is not None and not (self.language in ("java", "rust", "go") or self.is_op(start - 1, "=") and self.language != "kotlin"):
                name = snake(key)
                named[name] = self.value(start, b, depth, raw or name in ("input_schema", "schema")) if start < b else self.resolve([key], depth, raw, self.tokens[a].line)
            else:
                positional.append((a, b))
        return positional, Val("dict", named, self.tokens[i].line, opened=opened)

    # ------------------------------------------------------------ the SDKs

    def shape(self, name, line):
        """What a type name alone says: `ThinkingConfigDisabled` is {"type": "disabled"}."""
        name = re.sub(r"^Beta", "", re.sub(r"Params?$", "", name))
        entry = lambda **fields: Val("dict", {k: Val("str", v, line) for k, v in fields.items()}, line, code=name)
        if match := re.fullmatch(r"(?:ThinkingConfig(?:ParamOf)?)(Enabled|Disabled|Adaptive|BetweenTools)", name):
            return entry(type=snake(match.group(1)))
        if match := re.fullmatch(r"ToolChoice(?:ParamOf)?(Any|Auto|None|Tool)", name):
            return entry(type=match.group(1).lower())
        if re.fullmatch(r"CacheControl(?:Ephemeral)?", name):
            return entry(type="ephemeral")
        if match := re.fullmatch(r"(User|Assistant|System)Message", name):
            return entry(role=match.group(1).lower())
        if re.fullmatch(r"TextBlock", name):
            return entry(type="text")
        if name in ("McpToolset", "MCPToolset"):
            return entry(type="mcp_toolset")
        if kind := dated_tool(name):
            named = {"advisor": "advisor", "wait": "wait"}.get(kind.rsplit("_", 1)[0])
            return entry(type=kind, name=named) if named else entry(type=kind)
        return Val("dict", {}, line, code=name)

    def construct(self, name, i, depth, raw, line):
        """`new Type(...)`, `Type::new(...)`, `Type.new(...)`, and `Type(...)` of Kotlin."""
        if NOT_OURS.search(name):
            return Val("unknown", line=line)
        positional, named = self.arguments(i, depth, raw)
        held = self.shape(name, line)
        if i < 0:
            return held
        first = lambda n: self.value(*positional[n], depth, raw) if len(positional) > n else None
        plain = re.sub(r"^Beta", "", re.sub(r"Params?$", "", name))
        order = ("model", "messages", "max_tokens") if PARAMS.fullmatch(name) and self.language == "rust" else ("budget_tokens",) if plain == "ThinkingConfigEnabled" else ("name",) if plain == "ToolChoiceTool" else ("mcp_server_name",) if plain in ("McpToolset", "MCPToolset") else ("model",) if plain.startswith("AdvisorTool") or plain == "Fallback" else ("text",) if plain == "TextBlock" else ("name", "input_schema") if plain == "Tool" else ()
        if re.search(r"InputSchema$", name) or name in WRAPS and len(positional) == 1:
            return first(0) or Val("unknown", line=line)
        fields = {key: first(n) for n, key in enumerate(order) if first(n) is not None}
        if "input_schema" in fields and fields["input_schema"].kind != "dict":
            del fields["input_schema"]
        return Val("dict", {**held.value, **fields, **named.value}, line, opened=named.opened or len(positional) > len(order), code=name)

    def call(self, path, word, i, depth, raw, line):
        """A call that is not a method of a known value: ([value], [])."""
        kind = path[-1] if path else ""
        plain = re.sub(r"^Beta", "", re.sub(r"Param$", "", kind))
        positional, named = self.arguments(i, depth, raw)
        first = lambda n=0: self.value(*positional[n], depth, raw) if len(positional) > n else Val("unknown", line=line)
        entry = lambda **fields: Val("dict", {k: v if isinstance(v, Val) else Val("str", v, line) for k, v in fields.items()}, line)
        full = "::".join([kind, word]) if self.language == "rust" else ".".join([kind, word]).strip(".")
        if kind[:1].isupper() and (word in ("new", "builder", "default") or word == "with" and self.language == "php" or word == "of" and self.shape(kind, line).value):
            return self.construct(kind, i, depth, raw, line), []
        if full in LISTS:
            return (first() if self.language == "rust" else Val("list", [self.value(a, b, depth, raw) for a, b in positional], line)), []
        if full in MAPS:
            result = Val("dict", {}, line)
            if self.language == "kotlin":
                for a, b in positional:
                    key, start = self.key(a, b)
                    if key is None:
                        result.opened = True
                    else:
                        result.value[key] = self.value(start, b, depth, raw)
            else:
                for (a, b), (c, d) in zip(positional[::2], positional[1::2]):
                    key = self.value(a, b, depth).text()
                    result.value[key or "?"] = self.value(c, d, depth, raw)
            return result, []
        go = re.sub(r"^NewBeta", "New", word)
        if match := re.fullmatch(r"New(User|Assistant|System)Message", go):
            return entry(role=match.group(1).lower(), content=Val("list", [self.value(a, b, depth, raw) for a, b in positional], line)), []
        if plain == "Message" and word in ("user", "assistant", "system"):
            return entry(role=word, content=first()), []
        if go == "NewTextBlock" or plain in ("ContentBlock", "TextBlock") and word == "text":
            return entry(type="text", text=first()), []
        if match := re.fullmatch(r"(?:Beta)?ThinkingConfigParamOf(Enabled)", word):
            return entry(type="enabled", budget_tokens=first()), []
        if plain in ("ThinkingConfig", "Resumption") and word in ("enabled", "adaptive", "disabled", "between_tools"):
            return (entry(type=word, budget_tokens=first()) if word == "enabled" and positional else entry(type=word)), []
        if plain == "ToolChoice" and word in ("any", "auto", "none", "tool") or re.fullmatch(r"(?:Beta)?ToolChoiceParamOfTool", word):
            word = "tool" if "Of" in word else word
            return (entry(type=word, name=first()) if word == "tool" else entry(type=word)), []
        if plain == "CacheControl" and word == "ephemeral" or re.fullmatch(r"New(?:Beta)?CacheControlEphemeralParam", word):
            return entry(type="ephemeral"), []
        if re.fullmatch(r"(?:Beta)?FallbacksParamOfDefault", word):
            return Val("str", "default", line), []
        if (word in WRAPS or re.fullmatch(r"of[A-Z]\w*", word)) and len(positional) == 1:
            return first(), []
        if word == "getenv" or word == "env" or word == "fetch":
            fallback = self.value(*positional[1], depth, raw).copy(sure=False) if len(positional) > 1 else Val("unknown", line=line)
            return fallback, []
        if not path and self.language == "kotlin" and word[:1].isupper():
            return self.construct(word, i, depth, raw, line), []
        return Val("unknown", line=line), []

    def method(self, held, word, i, depth, raw):
        """`value.word(...)`: a setter of a builder, or something that keeps the value."""
        if word in KEEPS or held.kind not in ("dict", "list"):
            if word in ("or", "or_else", "unwrap_or", "unwrap_or_else", "orElse", "getOrDefault", "unwrap_or_default"):
                positional, _ = self.arguments(i, depth)
                return self.value(*positional[0], depth, raw).copy(sure=False) if positional and held.kind == "unknown" else held.copy(sure=False)
            return held if word in KEEPS else Val("unknown", line=held.line)
        if held.kind == "list":
            return held.copy(opened=True)
        positional, named = self.arguments(i, depth)
        name, line = snake(word), self.tokens[i].line
        first = lambda n=0, keep=False: self.value(*positional[n], depth, keep) if len(positional) > n else Val("unknown", line=line)
        fields, change = dict(held.value), {}
        text = lambda value: Val("str", value, line)
        if name in ("put_additional_body_property", "extra_field", "put_additional_property", "set", "put", "insert"):
            key = first().text()
            change = {key: first(1)} if key and len(positional) > 1 else {}
        elif match := re.fullmatch(r"add_(user|assistant|system)_message(?:_of_\w+)?", name):
            change = {"messages": self.longer(fields.get("messages"), Val("dict", {"role": text(match.group(1)), "content": first()}, line))}
        elif name.startswith("add_"):
            key = re.sub(r"_of_.*", "", name[4:])
            change = {key if key.endswith("s") else key + "s": self.longer(fields.get(key if key.endswith("s") else key + "s"), first())}
        elif name == "enabled_thinking":
            change = {"thinking": Val("dict", {"type": text("enabled"), "budget_tokens": first()}, line)}
        elif name == "tool_tool_choice":
            change = {"tool_choice": Val("dict", {"type": text("tool"), "name": first()}, line)}
        elif positional:
            key = re.sub(r"_of_.*", "", name)
            change = {key: first(keep=key in ("input_schema", "schema"))}
            if key == "input_schema" and change[key].kind == "dict" and not change[key].get("type"):
                change = {}
        elif named.value:
            change = {name: named}
        return held.copy(value={**fields, **change})

    @staticmethod
    def longer(listed, item):
        if listed is None or listed.kind != "list":
            return Val("list", [item], item.line, opened=listed is not None)
        return listed.copy(value=[*listed.value, item])

    def resolve(self, path, depth, raw, line):
        """A name: a model constant, a value of an enum, or something defined in this file."""
        last = path[-1] if path else ""
        if found := constant_id(last) or beta_id(last):
            return Val("str", found, line)
        if last == "new" and self.language == "ruby" and len(path) > 1:
            return self.construct(path[-2], -1, depth, raw, line)
        joined = snake("_".join(path))
        for word, pattern in ENUMS:
            match = pattern.search(last) if word in joined and len(path) > 1 else None
            if match:
                return Val("str", match.group(1).lower().replace("x_high", "xhigh"), line)
        if len(path) > 1 and re.fullmatch(r"(?:Beta)?FallbacksParam", path[-2]) and last == "Default":
            return Val("str", "default", line)
        places = self.names.get(last.lstrip("$@"), []) if len(path) == 1 or path[0] in ("self", "this", "Self", "static", "$this", "$self") or path[0][:1].isupper() else []
        if not places or len(places) > 4:
            return Val("unknown", line=line, code=".".join(path))
        values = [self.value(a, b, depth, raw) for a, b in places]
        if len(values) == 1:
            return values[0].copy(source=last) if values[0].kind != "unknown" else values[0]
        if all(v.kind == values[0].kind == "str" and v.value == values[0].value for v in values):
            return values[0]
        return Val("choice", [v.copy(sure=False) for v in values], line)

    # ------------------------------------------------------------ requests

    def take(self, params, start, end, kind, typed, streaming=False):
        if params.kind != "dict" or not set(params.value) & {"max_tokens", "messages", "model"} or self.covered[start]:
            return
        end = min(end, len(self.covered) - 1)
        self.covered[start:end + 1] = b"\1" * (end + 1 - start)
        self.on_line.setdefault(params.line, len(self.requests))
        self.requests.append(Found(params, self.tokens[start].line, self.last_line(end - 1), kind, typed, streaming))

    def find_typed(self):
        """Parameter types: MessageCreateParams, anthropic.MessageNewParams, BatchCreateParams.Request.Params."""
        t = self.tokens
        streams = bool(re.search(r"create_?stream|NewStreaming|messages\.stream|messages->stream", self.text, re.I))
        for i, token in enumerate(t):
            if token.kind != "name" or not (PARAMS.fullmatch(token.text) or token.text == "Params" and self.is_op(i - 1, ".") and self.is_name(i - 2) and t[i - 2].text == "Request"):
                continue
            start = i
            if self.is_name(i + 1) and self.is_op(i + 2, "=") and self.is_name(i + 3) and t[i + 3].text == "new":
                start = i + 3  # MessageCreateParams parameters = new() { ... }
            elif self.is_name(i - 1) and t[i - 1].text == "new":
                start = i - 1
            elif not self.is_op(i + 1, "{", ".", "::", "("):
                continue
            if self.is_op(i + 1, "{") and self.language in ("rust", "java", "csharp") and self.is_name(i - 1) and t[i - 1].text in ("struct", "class", "impl", "for", "record", "enum"):
                continue
            held, end = self.chain(start, len(t), 0, False)
            batch = "Batch" in token.text or token.text == "Params"
            count = "Count" in token.text
            self.take(held, start, end, "batch" if batch else "count" if count else "messages", True, streams)

    def find_calls(self):
        """Ruby and PHP, and named arguments anywhere: client.messages.create(model: ..., max_tokens: ...)."""
        t, sent, opened = self.tokens, set(), {b: a for a, b in self.match.items()}
        for i, token in enumerate(t):
            if token.kind != "name" or token.text.lower().replace("_", "") not in ("create", "stream", "createstream", "createstreaming", "counttokens", "streamraw", "toolrunner", "parse", "new", "newstreaming") or not self.is_op(i + 1, "(") or not self.is_op(i - 1, *JOINS):
                continue
            before = i - 2 if self.is_name(i - 2) else opened.get(i - 2, 0) - 1
            if not self.is_name(before) or t[before].text.lower() != "messages":
                continue
            positional, named = self.arguments(i + 1, 0)
            held = named if named.value else next((v for v in (self.value(*p) for p in positional) if v.kind == "dict" and v.value), named)
            known = self.on_line.get(held.line) if held is not named else None
            if known is not None:  # the parameters were built before, and this is the call that sends them
                if known not in sent:
                    self.requests[known] = self.requests[known]._replace(streaming="tream" in token.text, kind="count" if "ount" in token.text else self.requests[known].kind)
                sent.add(known)
                continue
            self.take(held, before, self.match.get(i + 1, i + 1), "count" if "ount" in token.text else "messages", True, "tream" in token.text)

    def find_bodies(self):
        """A map, struct, or hash that has the fields of a Messages request."""
        t = self.tokens
        for i, token in enumerate(t):
            word = token.text.strip("\"'") if token.kind in ("name", "string") else ""
            if word not in ("max_tokens", "maxTokens", "MaxTokens"):
                continue
            outer = self.around[i]
            while outer >= 0 and self.language == "csharp" and t[outer].text in ("[", "{") and self.match.get(outer, 0) - outer <= 8 and self.around[outer] >= 0:
                outer = self.around[outer]
            if outer < 0 or outer not in self.match or self.covered[outer]:
                continue
            start = outer
            while start and (t[start - 1].kind == "name" and t[start - 1].text not in ("return", "in", "do", "else", "then", "impl", "struct") or self.is_op(start - 1, ".", "::", "!", "[", "]", "}", "{") and self.language in ("go", "rust") and start - 1 > outer - 8 and not self.is_op(start - 1, "{") or self.is_op(start - 1, ".", "::")):
                start -= 1
            head = "".join(x.text for x in t[start:outer])
            if NOT_OURS.search(head) or start and t[start - 1].text in ("struct", "class", "impl", "enum", "interface", "fn", "func", "def", "fun", "function"):
                continue
            held, end = self.chain(start, self.match[outer] + 1, 0, False)
            if held.kind != "dict" or not held.value:
                held = self.group(outer, 0, False, typed=True)
            if held.kind == "dict" and {"max_tokens", "messages", "model"} <= set(held.value):
                self.take(held, outer, self.match[outer], "batch" if self.in_batch(outer) else "raw", False, held.get("stream") is not None)

    def in_batch(self, i):
        """Is this group the `params` of an entry with a `custom_id`?"""
        outer = self.around[i]
        while outer >= 0 and self.tokens[outer].text == "(":
            outer = self.around[outer]
        return outer >= 0 and any(t.kind in ("name", "string") and snake(t.text.strip("\"'")) == "custom_id" for t in self.tokens[outer:min(i, outer + 40)])

    # ------------------------------------------------------------ model IDs

    def find_ids(self):
        for i, token in enumerate(self.tokens):
            if token.kind == "string" and "laude-" in token.text:
                text = self.string(i).text() or ""
                if LITERAL_ID.fullmatch(text):
                    self.strings.append((text, token.line, self.label(i)))
            elif token.kind == "name" and "laude" in token.text.lower() and (found := constant_id(token.text)) and not self.is_op(i + 1, "="):
                self.strings.append((found, token.line, self.label(i, constant=True)))

    def label(self, i, constant=False):
        """The setting that a value belongs to: `Model: x`, `.model(x)`, `const MODEL: &str = x`."""
        t = self.tokens
        if self.is_op(i + 1, "=>", ":") and not constant:
            return "<key>"
        while constant and self.is_op(i - 1, *JOINS):
            i -= 2
        j, line = i - 1, t[i].line
        if self.is_op(j, ":") and self.language == "ruby" and not self.is_name(j - 1):
            j -= 1
        for _ in range(12):
            if j < 0 or t[j].line < line - 1 or self.is_op(j, ";", "{", "}", ",", "[", "==", "!=", "=>") and not (self.is_op(j, "=>") and t[j - 1].kind == "string"):
                return ""
            if self.is_op(j, "=", ":=", ":", "=>"):
                k = j - 1
                colon = next((c for c in range(j - 1, max(-1, j - 7), -1) if self.is_op(c, ":")), None) if self.is_op(j, "=") else None
                if colon is not None and self.is_name(colon - 1):
                    k = colon - 1
                elif self.language == "go" and self.is_op(j, "=") and self.is_name(k) and self.is_name(k - 1) and t[k].text in ("string", "Model"):
                    k -= 1
                return t[k].text.strip("\"'$@:") if t[k].kind in ("name", "string") else ""
            if self.is_op(j, "(") and self.is_name(j - 1) and re.fullmatch(r"(?:with_?)?(?:default_?)?model(?:_?(?:id|name))?", t[j - 1].text, re.I):
                return "model"
            j -= 1
        return ""


def read_source(text, language):
    return Source(text, language)


def shell_bodies(text):
    """[(request body as Val, line, is it part of a batch)] for the JSON that a shell script or an .http file sends. Holes like $MODEL stay text."""
    found, at, work = [], 0, 0
    for match in re.finditer(r"\{", text):
        if match.start() < at:
            continue
        if work > 5_000_000:
            raise ValueError("too many open braces")
        depth, quoted, end, i = 0, False, 0, match.start()
        limit = min(len(text), i + 60_000)
        while i < limit:
            char = text[i]
            if quoted:
                if char == "\\":
                    i += 1
                elif char == '"':
                    quoted = False
            elif char == '"':
                quoted = True
            elif char in "{}":
                depth += 1 if char == "{" else -1
                if not depth:
                    end = i + 1
                    break
            i += 1
        work += i - match.start()
        body = text[match.start():end] if end else ""
        if '"model"' not in body and '"max_tokens"' not in body or '"messages"' not in body:
            continue
        at, offset = end, text.count("\n", 0, match.start())
        module = read_js("(" + re.sub(r"'\"?\$\{?\w+\}?\"?'", "", body) + ")", ".js")
        for entry in module.dicts:
            held = module.reader.value(*entry)
            if held.kind == "dict" and "messages" in held.value and {"max_tokens", "model"} & set(held.value):
                for part in held.below():
                    part.line += offset
                found.append((held, held.line, '"custom_id"' in body))
                break
    return found
