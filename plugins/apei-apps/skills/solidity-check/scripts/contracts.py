"""Outlines Solidity files: contracts, their state variables with storage slots, and functions. Not a compiler."""

import re

import apei_code

MUTABILITY = {"public", "private", "internal", "external", "constant", "immutable", "transient", "override", "virtual", "view", "pure", "payable"}
NOT_VARIABLE = {"function", "modifier", "event", "error", "using", "struct", "enum", "constructor", "receive", "fallback", "type", "import", "pragma", "assembly", "layout"}


class Function:
    __slots__ = ("name", "kind", "line", "head", "start", "stop", "parameters")

    def __init__(self, name, kind, line, head, start, stop, parameters):
        self.name, self.kind, self.line, self.head, self.start, self.stop, self.parameters = name, kind, line, head, start, stop, parameters

    @property
    def is_open(self):
        return bool({"public", "external"} & set(self.head)) or self.kind == "function" and not {"internal", "private"} & set(self.head)  # public by default before 0.5.0

    @property
    def is_view(self):
        return bool({"view", "pure"} & set(self.head))

    def guards(self):
        """Modifier names after the parameter list, without visibility and returns."""
        depth, result = 0, []
        for i, word in enumerate(self.head):
            if word == "returns":
                break
            depth += (word in "([") - (word in ")]")
            if depth == 0 and re.match(r"[A-Za-z_]", word) and word not in MUTABILITY and (i == 0 or self.head[i - 1] != "."):
                result.append(word)
        return result


class Variable:
    __slots__ = ("name", "type", "line", "fixed")

    def __init__(self, name, kind, line, fixed):
        self.name, self.type, self.line, self.fixed = name, kind, line, fixed


class Contract:
    def __init__(self, source, name, kind, line, bases, start, stop):
        self.source, self.name, self.kind, self.line, self.bases, self.start, self.stop = source, name, kind, line, bases, start, stop
        self.variables, self.functions, self.structs, self.enums = [], [], {}, set()

    def stored(self):
        return [v for v in self.variables if not v.fixed]


class Source:
    def __init__(self, name, text):
        self.name, self.raw, self.lines = name, text, text.splitlines()
        self.tokens = apei_code.tokenize(text, "solidity")
        self.close, stack = {}, []
        for i, t in enumerate(self.tokens):
            if t.kind == "op":
                if t.text in ("(", "{", "["):
                    stack.append(i)
                elif t.text in (")", "}", "]") and stack:
                    self.close[stack.pop()] = i
        for i in stack:
            self.close[i] = len(self.tokens) - 1
        self.open = {v: k for k, v in self.close.items()}
        self.balanced = not stack
        self.contracts, self.structs = [], {}
        self.outline()

    def text(self, i):
        return self.tokens[i].text if 0 <= i < len(self.tokens) else ""

    def words(self, start, stop):
        return [t.text for t in self.tokens[start:stop]]

    def outline(self):
        i = 0
        while i < len(self.tokens):
            word = self.text(i)
            if word in ("contract", "library", "interface") and self.tokens[i + 1:i + 2] and self.tokens[i + 1].kind == "name":
                brace = i + 1
                while brace < len(self.tokens) and self.text(brace) != "{":
                    brace = self.close.get(brace, brace) + 1 if self.text(brace) in ("(", "[") else brace + 1
                bases, depth, fresh = [], 0, False
                for word_at in self.words(i + 2, brace):
                    depth += (word_at in "([") - (word_at in ")]")
                    if depth:
                        continue
                    if word_at in ("is", ","):
                        fresh = True
                    elif word_at == ".":
                        bases.pop()
                        fresh = True
                    elif fresh and re.match(r"\w", word_at):
                        bases.append(word_at)
                        fresh = False
                kind = "abstract" if word == "contract" and self.text(i - 1) == "abstract" else word
                contract = Contract(self, self.text(i + 1), kind, self.tokens[i].line, bases, brace + 1, self.close.get(brace, len(self.tokens)))
                self.members(contract)
                self.contracts.append(contract)
                i = contract.stop
            elif word == "struct" and self.text(i + 2) == "{":
                self.structs[self.text(i + 1)] = self.fields(i + 3, self.close.get(i + 2, i + 3))
                i = self.close.get(i + 2, i)
            i += 1

    def members(self, contract):
        i = contract.start
        while i < contract.stop:
            word, begin = self.text(i), i
            if word in ("function", "constructor", "receive", "fallback", "modifier"):
                i = self.function(contract, i, word) + 1
                continue
            if word == "struct":
                brace = i + 2
                contract.structs[self.text(i + 1)] = self.fields(brace + 1, self.close.get(brace, brace))
                i = self.close.get(brace, brace) + 1
                continue
            if word == "enum":
                contract.enums.add(self.text(i + 1))
                i = self.close.get(i + 2, i + 2) + 1
                continue
            while i < contract.stop and self.text(i) != ";":
                i = self.close.get(i, i) + 1
            if word not in NOT_VARIABLE:
                self.variable(contract, begin, i)
            i += 1

    def function(self, contract, i, kind):
        at = i + 1
        name = self.text(at) if self.tokens[at].kind == "name" and kind in ("function", "modifier") else kind
        while at < contract.stop and self.text(at) not in ("(", "{", ";"):
            at += 1
        if name == contract.name:  # the constructor of old versions; since 0.5.0 the compiler refuses the name
            name = kind = "constructor"
        parameters = {}
        if self.text(at) == "(":
            for part in self.parts(at):
                words = [w for w in self.words(*part) if w not in ("memory", "calldata", "storage", "payable")]
                if len(words) > 1 and re.match(r"[A-Za-z_]", words[-1]):
                    parameters[words[-1]] = "".join(words[:-1])
            at = self.close[at] + 1
        head = at
        while at < contract.stop and self.text(at) not in ("{", ";"):
            at = self.close.get(at, at) + 1 if self.text(at) in ("(", "[") else at + 1
        stop = self.close.get(at, at) if self.text(at) == "{" else at
        contract.functions.append(Function(name, kind, self.tokens[i].line, self.words(head, at), at + 1, stop, parameters))
        return stop

    def parts(self, opening):
        """(start, stop) of the comma-separated parts inside a pair of brackets."""
        end, start, at, result = self.close.get(opening, opening), opening + 1, opening + 1, []
        while at < end:
            if self.text(at) in ("(", "{", "["):
                at = self.close.get(at, at)
            elif self.text(at) == ",":
                result.append((start, at))
                start = at + 1
            at += 1
        return [*result, (start, end)] if end > start else result

    def variable(self, contract, begin, end):
        stop, depth = end, 0
        for i in range(begin, end):
            depth += (self.text(i) in ("(", "[", "{")) - (self.text(i) in (")", "]", "}"))
            if self.text(i) == "=" and depth == 0:
                stop = i
                break
        words = self.words(begin, stop)
        if len(words) < 2 or self.tokens[stop - 1].kind != "name":
            return
        kind = [w for i, w in enumerate(words[:-1]) if w not in MUTABILITY and not (w in ("(", ")") and "override" in words[:i] and words[0] != "mapping")]
        fixed = bool({"constant", "immutable", "transient"} & set(words))
        contract.variables.append(Variable(words[-1], join(kind), self.tokens[stop - 1].line, fixed))

    def fields(self, start, stop):
        result, begin = [], start
        for i in range(start, stop):
            if self.text(i) == ";":
                words = self.words(begin, i)
                if len(words) > 1:
                    result.append((words[-1], join(words[:-1])))
                begin = i + 1
        return result


def join(words):
    """A type in one spelling. The names inside a mapping (0.8.18 and newer) do not matter."""
    text = " ".join(words).replace(" ( ", "(").replace(" ) ", ")").replace(" )", ")").replace("( ", "(").replace(" [ ", "[").replace(" [", "[").replace("[ ", "[").replace(" ]", "]").replace(" . ", ".")
    text = re.sub(r"(\w[\w.\[\]]*) \w+ ?=>", r"\1 =>", text)
    text = re.sub(r"=> ?(\w[\w.\[\]]*) \w+\)", r"=> \1)", text)
    text = re.sub(r"\b(uint|int)\b", r"\g<1>256", text)
    return re.sub(r"\s+", " ", re.sub(r"\baddress payable\b", "address", text)).strip()


def width(kind, project):
    """(bytes, starts a new slot) of a type in storage, or None when it is not known."""
    if match := re.fullmatch(r"(?:u?int)(\d+)", kind):
        return int(match.group(1)) // 8, False
    if match := re.fullmatch(r"bytes(\d+)", kind):
        return int(match.group(1)), False
    if kind == "bool":
        return 1, False
    if kind == "address":
        return 20, False
    if kind.startswith("mapping") and kind.endswith(")") or kind in ("string", "bytes") or kind.endswith("[]"):
        return 32, True
    if match := re.fullmatch(r"(.+)\[(\d[\d_]*)\]", kind):
        inner = width(match.group(1), project)
        if not inner:
            return None
        count = int(match.group(2).replace("_", ""))
        each = 32 // inner[0] if inner[0] <= 16 else 1
        slots = (count + each - 1) // each if inner[0] <= 32 else count * (inner[0] // 32)
        return slots * 32, True
    name = kind.rsplit(".", 1)[-1]
    if name in project.enums:
        return 1, False
    if name in project.contract_names or re.fullmatch(r"I[A-Z]\w*", name) and name not in project.structs:
        return 20, False
    if name in project.structs:
        total = place([(n, t) for n, t in project.structs[name]], project)
        return (total[1] * 32, True) if total else None
    return None


def place(variables, project):
    """([(name, type, slot, offset)], number of slots), or None when a type is not known."""
    slot, offset, result = 0, 0, []
    for name, kind in variables:
        size = width(kind, project)
        if size is None:
            return None
        length, whole = size
        if offset and (whole or offset + length > 32):
            slot, offset = slot + 1, 0
        result.append((name, kind, slot, offset))
        if whole:
            slot += max(1, (length + 31) // 32)
        else:
            offset += length
            if offset == 32:
                slot, offset = slot + 1, 0
    return result, slot + (offset > 0)
