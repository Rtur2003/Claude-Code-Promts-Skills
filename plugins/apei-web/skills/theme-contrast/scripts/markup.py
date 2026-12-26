"""A tolerant reader for markup in HTML, JSX, TSX, Vue, Svelte, and Angular templates. It builds a small tree and keeps
apart what is written in the file and what is only known at run time.

Edit shared/markup.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only. Nothing is executed.

    tree = read(text, "jsx")          kinds: html, jsx, vue, svelte, angular
    tree.nodes                        top-level nodes; walk(nodes) visits all of them
    tree.styles                       [(css text, first line)]
"""

import html
import re
from bisect import bisect_right
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_CLOSES = {"li": ({"li"}, {"ul", "ol", "menu"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}),
           "tr": ({"tr", "td", "th"}, {"table"}), "td": ({"td", "th"}, {"tr", "table"}), "th": ({"td", "th"}, {"tr", "table"}),
           "tbody": ({"thead", "tbody", "tr", "td", "th"}, {"table"}), "option": ({"option"}, {"select", "datalist", "optgroup"})}
_ENDS_P = {"address", "article", "aside", "blockquote", "div", "dl", "fieldset", "footer", "form", "h1", "h2", "h3", "h4", "h5",
           "h6", "header", "hr", "main", "nav", "ol", "p", "pre", "section", "table", "ul"}
_WORDS_BEFORE_JSX = {"return", "default", "case", "yield", "else", "do", "in", "of", "await", "typeof", "void"}
_TEMPLATE = re.compile(r"\{\{|\{%|<%|<\?|\$\{")


class MarkupError(ValueError):
    def __init__(self, message, line):
        super().__init__(f"line {line}: {message}")
        self.line = line


class Attr:
    """value is the static text, or None when it depends on code. raw is the source of the value."""

    __slots__ = ("name", "value", "raw", "line", "written")

    def __init__(self, name, value, raw, line, written=None):
        self.name, self.value, self.raw, self.line, self.written = name, value, raw, line, written or name


class Text:
    __slots__ = ("text", "line")

    def __init__(self, text, line):
        self.text, self.line = text, line


class Expr:
    """An expression between elements. nodes are the elements inside it; shape is its source with every
    element replaced by one \\0 character."""

    __slots__ = ("raw", "shape", "nodes", "line", "parent")

    def __init__(self, raw, shape, nodes, line):
        self.raw, self.shape, self.nodes, self.line, self.parent = raw, shape, nodes, line, None


class Node:
    """spread: something in the tag can add attributes that the file does not show."""

    __slots__ = ("tag", "attrs", "events", "spread", "children", "line", "end_line", "parent", "in_prop")

    def __init__(self, tag, line):
        self.tag, self.line, self.end_line = tag, line, line
        self.attrs, self.events, self.children = {}, {}, []
        self.spread, self.parent, self.in_prop = False, None, False

    @property
    def native(self):
        """A plain HTML or SVG element, not a component or custom element."""
        return bool(self.tag) and self.tag[0].islower() and not re.search(r"[.\-:]", self.tag) and self.tag not in ("component", "slot", "template")

    def static(self, name):
        attr = self.attrs.get(name)
        return attr.value if attr else None


class Tree:
    def __init__(self, nodes, styles, problems):
        self.nodes, self.styles, self.problems = nodes, styles, problems


def walk(nodes):
    """Every element below nodes, parents first."""
    stack = list(reversed(nodes))
    while stack:
        item = stack.pop()
        if isinstance(item, Node):
            yield item
            stack.extend(reversed(item.children))
        elif isinstance(item, Expr):
            stack.extend(reversed(item.nodes))


def ancestors(node):
    """The elements around a node, innermost first. Expressions between them are passed over."""
    node = node.parent
    while node is not None:
        if isinstance(node, Node):
            yield node
        node = node.parent


def literal(code):
    """The text of a JavaScript literal, or None when the code is anything else."""
    code = code.strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?|true|false", code):
        return code
    if len(code) > 1 and code[0] == code[-1] and code[0] in "\"'`" and code[0] not in code[1:-1] and not (code[0] == "`" and "${" in code):
        return code[1:-1]
    return None


def add_attribute(node, kind, name, value, raw, line, dynamic):
    """Sorts one attribute of any dialect into attrs, events, or spread."""
    written = name
    if kind == "jsx":
        if re.match(r"on[A-Z]", name):
            node.events[name[2:].lower()] = raw
            return
        name = {"htmlFor": "for", "className": "class"}.get(name, name if name.startswith("aria") else name.lower() if node.native else name)
    else:
        event = re.match(r"(?:@|v-on:|x-on:|on:)([\w:-]+)", name) or re.match(r"\((\w+)(?:\.[\w.-]+)?\)\Z", name) \
            or (re.match(r"on([a-z]+)\Z", name) if kind in ("svelte", "html") else None)
        if event:
            node.events[event.group(1).lower()] = raw
            if ".prevent" in name:
                node.events[event.group(1).lower() + ".prevent"] = raw
            return
        if name in ("v-bind", "v-on", "x-bind", "v-html", "v-text", "v-slot") or name.startswith((":[", "v-bind:[", "use:", "x-data", "*ng")):
            if name in ("v-html", "v-text"):
                node.children.append(Expr(raw, raw, [], line))
                if name == "v-html":
                    node.attrs["innerhtml"] = Attr("innerhtml", None, raw, line, written)
            else:
                node.spread = node.spread or not name.startswith(("x-data", "*ng", "v-slot"))
            return
        bound = re.match(r"(?:v-bind:|x-bind:|:|\.)([\w-]+)|\[(?:attr\.)?([\w-]+)\]\Z", name) if kind in ("vue", "html") else None
        if bound:
            name, dynamic, value = bound.group(1) or bound.group(2), True, None
        elif name.startswith("bind:"):
            name, dynamic, value = name[5:], True, None
        elif name.startswith(("#", "{", "&")) or _TEMPLATE.search(name):
            node.spread = node.spread or not name.startswith("#")
            return
        if node.native:
            name = name.lower()
    if dynamic:
        value = literal(raw)
    elif value is not None and kind != "jsx" and _TEMPLATE.search(value):
        value = None
    node.attrs[name] = Attr(name, value, raw, line, written)


def read(text, kind):
    if kind == "html":
        return _read_html(text)
    if kind == "angular":
        return _read_html(_without_blocks(text))
    if kind == "jsx":
        scanner = _Scanner(text, "jsx")
        scanner.script(0, None)
        return Tree(scanner.roots, [], scanner.problems)
    if kind == "vue":
        styles = _styles(text)
        opening = re.search(r"^<template\b([^>]*)>", text, re.M)
        if not opening:
            return Tree([], styles, [])
        if re.search(r"\blang\s*=\s*[\"']?(?!html)\w+", opening.group(1)):
            return Tree([], styles, [(text.count("\n", 0, opening.start()) + 1, "the template is not written in HTML")])
        after = re.compile(r"^<(?:script|style)\b", re.M).search(text, opening.end())
        closing = text.rfind("</template>", 0, after.start() if after else len(text))
        scanner = _Scanner(text, "vue")
        nodes = scanner.markup(opening.end(), closing if closing > opening.end() else len(text))
        return Tree(nodes, styles, scanner.problems)
    scanner = _Scanner(text, "svelte")
    return Tree(scanner.markup(0, len(text)), _styles(text), scanner.problems)


_ANGULAR = re.compile(r"""<!--.*?-->|<(?:"[^"]*"|'[^']*'|[^>"'])*>|\{\{.*?\}\}|@let\s[^;]*;|@(?:if|else|for|empty|switch|case|default|defer|placeholder|loading|error)\b|\}""", re.S)


def _without_blocks(text):
    """Turns the block syntax of Angular 17 (`@if (x) { ... } @else { ... }`) into `{{ }}` marks that say: what
    follows depends on run time. Line numbers stay."""
    out, at, open_blocks = [], 0, 0
    while True:
        match = _ANGULAR.search(text, at)
        if not match:
            return "".join(out) + text[at:]
        piece, start = match.group(), match.start()
        out.append(text[at:start])
        at = match.end()
        if piece == "}":
            open_blocks -= open_blocks > 0
            out.append(" ")
        elif piece.startswith("@"):
            if not piece.startswith("@let"):
                at, depth = start, 0
                for at in range(start, min(len(text), start + 5000)):  # up to the bracket that opens the block
                    depth += (text[at] == "(") - (text[at] == ")")
                    if text[at] == "{" and not depth:
                        break
                    if text[at] in "<@" and not depth and at > start:
                        at = start
                        break
                if text[at:at + 1] != "{":  # an address or another text with an @
                    out.append(piece)
                    at = match.end()
                    continue
                at, open_blocks = at + 1, open_blocks + 1
            out.append("{{@}}" + "\n" * text.count("\n", start, at))
        else:
            out.append(piece)


def _styles(text):
    return [(m.group(1), text.count("\n", 0, m.start(1)) + 1) for m in re.finditer(r"<style\b[^>]*>(.*?)</style>", text, re.S | re.I)
            if not re.search(r"lang\s*=\s*[\"']?(sass|stylus)", m.group().split(">")[0])]


def _implied_ends(stack, tag):
    """Closes elements whose end tag HTML lets you leave out."""
    if tag in _ENDS_P and stack and stack[-1].tag == "p":
        stack.pop()
    closes, limits = _CLOSES.get(tag, ((), ()))
    for index in range(len(stack) - 1, -1, -1):
        if stack[index].tag in limits:
            break
        if stack[index].tag in closes:
            del stack[index:]
            if tag not in ("tr", "tbody"):
                break


class _Html(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.roots, self.stack, self.styles, self.raw = [], [], [], None

    def append(self, item):
        if self.stack:
            self.stack[-1].children.append(item)
            if isinstance(item, Node):
                item.parent = self.stack[-1]
        else:
            self.roots.append(item)

    def handle_starttag(self, tag, attrs, closed=False):
        line = self.getpos()[0]
        tag = re.match(r"[^{%<]*", tag).group() or tag  # `<li{% if x %} class="a"{% endif %}>`
        node = Node(tag, line)
        source = self.get_starttag_text() or ""
        node.end_line = line + source.count("\n")
        for name, value in attrs:
            if name not in node.attrs:
                add_attribute(node, "html", name, "" if value is None else value, value or "", line, False)
        _implied_ends(self.stack, tag)
        self.append(node)
        if tag in ("script", "style"):
            self.raw = tag
        if tag not in VOID and not closed:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        self.raw = None
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if self.raw == "style":
            self.styles.append((data, self.getpos()[0]))
        elif self.raw is None and data.strip():
            line = self.getpos()[0]
            self.append(Expr(data, data, [], line) if _TEMPLATE.search(data) else Text(data, line))


def _read_html(text):
    parser = _Html()
    parser.feed(text)
    parser.close()
    return Tree(parser.roots, parser.styles, [])


class _Scanner:
    CHUNK = re.compile(r"[^\"'`/<{}()\[\]]+")
    NAME = re.compile(r"[A-Za-z_$][\w$]*(?:[.:-][\w$-]+)*")
    ATTR = re.compile(r"[^\s=>/\"'{}]+")
    REGEX = re.compile(r"/(?![/*])(?:[^\\/\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*")

    def __init__(self, text, kind):
        self.text, self.kind, self.size = text, kind, len(text)
        self.roots, self.problems, self.depth = [], [], 0
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, index):
        return bisect_right(self.starts, index)

    def fail(self, message, index):
        raise MarkupError(message, self.line(min(index, self.size)))

    # ---- JavaScript

    def script(self, index, close, sink=None):
        """Walks over code up to the bracket `close` (or the end) and collects the elements in it.
        Returns the index of that bracket."""
        text, stack, last = self.text, [], None
        self.depth += 1
        if self.depth > 150:
            self.fail("nested too deeply", index)
        while index < self.size:
            chunk = self.CHUNK.match(text, index)
            if chunk:
                body = chunk.group().rstrip()
                if body:
                    last = index + len(body) - 1
                index = chunk.end()
                continue
            char = text[index]
            if char in "\"'":
                end = re.compile(r"(?:[^\\\n%s]|\\.|\\\n)*%s" % (char, char), re.S).match(text, index + 1)
                last = index = end.end() - 1 if end else index
            elif char == "`":
                last = index = self.template(index)
            elif char == "/":
                if text.startswith("//", index):
                    end = text.find("\n", index)
                    index = self.size if end < 0 else end
                    continue
                if text.startswith("/*", index):
                    end = text.find("*/", index + 2)
                    index = self.size if end < 0 else end + 2
                    continue
                pattern = self.REGEX.match(text, index) if self.value_position(last) else None
                last = index = pattern.end() - 1 if pattern else index
            elif char == "<":
                found = self.element_here(index, last) if self.kind == "jsx" else None
                if found:
                    node, end = found
                    (self.roots if sink is None else sink).append((node, index, end) if sink is not None else node)
                    last, index = end - 1, end
                    continue
                last = index
            elif char in "{([":
                stack.append(char)
                last = index
            elif char in "})]":
                if not stack and char == close:
                    self.depth -= 1
                    return index
                if stack:
                    stack.pop()
                last = index
            index += 1
        self.depth -= 1
        if close:
            self.fail(f"`{close}` is missing", self.size)
        return index

    def template(self, index):
        """Index of the backtick that closes the one at `index`."""
        position = index + 1
        for _ in range(self.size):
            match = re.compile(r"\\.|`|\$\{", re.S).search(self.text, position)
            if not match:
                self.fail("a template string is never closed", index)
            if match.group() == "`":
                return match.start()
            position = match.end()
            if match.group() == "${":
                position = self.script(position, "}", []) + 1
        return position

    def value_position(self, last):
        """Whether a value, and not an operator, is expected after the character at `last`."""
        if last is None:
            return True
        char = self.text[last]
        if char == ">":
            return self.text[last - 1:last] == "="
        if char in "(,=:[!&|?{;+-*%~^<":
            return True
        if char.isalnum() or char in "_$":
            word = re.search(r"[\w$.]*\Z", self.text[max(0, last - 30):last + 1]).group()
            return word in _WORDS_BEFORE_JSX
        return False

    def element_here(self, index, last):
        """(element, end index) when the `<` starts JSX, None when it is a comparison or a type."""
        if not self.value_position(last):
            return None
        after = self.text[index + 1:index + 2]
        if after != ">" and not re.match(r"[A-Za-z_$]", after):
            return None
        name = self.NAME.match(self.text, index + 1)
        if name:
            tail = self.text[name.end():name.end() + 12]
            if re.match(r"\s*(,|=[^>]|extends\s)", tail) or name.group() == "const":
                return None
            if re.match(r"\s*(?:\[\]|\|[^|]|&[^&])", tail):
                return None
            if tail[:1] == ">" and not self.text.find("</" + name.group(), name.end()) >= 0 and "/" not in tail[:2]:
                return None  # `<T>(x: T) => ...` or an old type assertion
            if tail[:2] == ">(":  # `<T>(x: T) => ...` in a file that also has a <T> element or type
                try:
                    return self.element(index)
                except MarkupError:
                    return None
        return self.element(index)

    # ---- JSX

    def element(self, start):
        """Reads one element and everything in it."""
        node, index, closed = self.tag(start)
        if closed:
            return node, index
        stack = [node]
        text = self.text
        while stack:
            stop = re.compile(r"[<{]").search(text, index)
            if not stop:
                self.fail(f"<{stack[-1].tag}> is never closed", start)
            if text[index:stop.start()].strip():
                body = text[index:stop.start()]
                line = self.line(index + len(body) - len(body.lstrip()))
                stack[-1].children.append(Text(html.unescape(body), line))
            index = stop.start()
            if text[index] == "{":
                index = self.expression(index, stack[-1])
            elif text.startswith("</", index):
                end = re.compile(r"</\s*([\w$.:-]*)\s*>").match(text, index)
                if not end or end.group(1) != stack[-1].tag:
                    self.fail(f"expected </{stack[-1].tag}>", index)
                stack.pop()
                index = end.end()
            else:
                child, index, closed = self.tag(index)
                child.parent = stack[-1]
                stack[-1].children.append(child)
                if not closed:
                    stack.append(child)
        return node, index

    def expression(self, index, parent):
        """Reads `{...}` between tags, adds it to the parent, and returns the index after it."""
        found = []
        end = self.script(index + 1, "}", found)
        raw = self.text[index + 1:end]
        shape, at = "", index + 1
        for node, first, after in found:
            shape += self.text[at:first] + "\0"
            at = after
        shape = re.sub(r"/\*.*?\*/|//[^\n]*", "", shape + self.text[at:end], flags=re.S).strip()
        if shape:
            item = Expr(raw, shape, [f[0] for f in found], self.line(index))
            item.parent = parent
            for node in item.nodes:
                node.parent = item
            value = literal(shape)
            parent.children.append(item if value is None or value in ("true", "false") else Text(value, item.line))
        return end + 1

    def tag(self, start):
        """Reads an opening tag. Returns (node, index after it, whether it closed itself)."""
        text, index = self.text, start + 1
        name = self.NAME.match(text, index)
        node = Node(name.group() if name else "", self.line(start))
        if name:
            index = name.end()
            if text[index:index + 1] == "<" and self.kind == "jsx":
                index = self.type_arguments(index)
        while True:
            index = re.compile(r"(?:\s+|/\*.*?\*/|//[^\n]*\n)*" if self.kind == "jsx" else r"\s*", re.S).match(text, index).end()
            if index >= self.size:
                self.fail(f"the tag <{node.tag} is never closed", start)
            if text.startswith("/>", index):
                node.end_line = self.line(index)
                return node, index + 2, True
            if text[index] == ">":
                node.end_line = self.line(index)
                return node, index + 1, self.kind != "jsx" and node.tag.lower() in VOID
            if text[index] == "{":
                found = []
                end = self.script(index + 1, "}", found)
                for inner, _, _ in found:
                    inner.in_prop = True
                    self.roots.append(inner)
                inside = text[index + 1:end].strip()
                if self.kind == "svelte" and re.fullmatch(r"[\w$]+", inside):
                    add_attribute(node, self.kind, inside, None, inside, self.line(index), True)
                elif inside.startswith(("...", "@attach")) or not inside.startswith("/*"):
                    node.spread = True
                index = end + 1
                continue
            attribute = self.ATTR.match(text, index)
            if not attribute:
                if text[index] in "/\"'}" and self.kind != "jsx":
                    index += 1
                    continue
                self.fail(f"unreadable tag <{node.tag}", index)
            line, index = self.line(index), attribute.end()
            equals = re.compile(r"\s*=\s*").match(text, index)
            value, raw, dynamic = "", "", False
            if equals and not (self.kind == "svelte" and text[index:index + 2] == "=>"):
                value, raw, dynamic, index = self.attribute_value(equals.end(), node)
            elif self.kind == "jsx":
                value = "true"
            add_attribute(node, self.kind, attribute.group(), value, raw, line, dynamic)

    def attribute_value(self, index, owner):
        """(static value, source, whether it is code, index after it)"""
        text = self.text
        char = text[index:index + 1]
        if char and char in "\"'":
            end = text.find(char, index + 1)
            if self.kind == "svelte":  # "a {b ? "x" : "y"} c": quotes inside the braces do not end the value
                end, dynamic = index + 1, False
                while end < self.size and text[end] != char:
                    if text[end] == "{":
                        end, dynamic = self.script(end + 1, "}", []), True
                    end += 1
                if dynamic:
                    raw = text[index + 1:end]
                    return None, raw[1:-1] if re.fullmatch(r"\{[^{}]*\}", raw) else raw, True, end + 1
            if end < 0:
                self.fail("a quoted value is never closed", index)
            raw = text[index + 1:end]
            return html.unescape(raw), raw, False, end + 1
        if char == "{" and self.kind != "vue":
            found = []
            end = self.script(index + 1, "}", found)
            for node, _, _ in found:
                node.in_prop, node.parent = True, None
                self.roots.append(node)
            return None, text[index + 1:end], True, end + 1
        if char == "<" and self.kind == "jsx":
            node, end = self.element(index)
            node.in_prop = True
            self.roots.append(node)
            return None, text[index:end], True, end
        plain = re.compile(r"[^\s>]*").match(text, index)
        return plain.group(), plain.group(), False, plain.end()

    def type_arguments(self, index):
        depth, start = 0, index
        while index < self.size:
            char = self.text[index]
            depth += (char == "<") - (char == ">" and self.text[index - 1] != "=")
            index += 1
            if not depth:
                return index
        self.fail("unreadable type arguments", start)

    # ---- Vue and Svelte

    def markup(self, index, stop):
        text, roots, stack = self.text, [], []
        pattern = re.compile(r"<!--|</?[A-Za-z]|<!|\{\{" if self.kind == "vue" else r"<!--|</?[A-Za-z]|<!|\{")

        def append(item):
            (stack[-1].children if stack else roots).append(item)
            if isinstance(item, (Node, Expr)):
                item.parent = stack[-1] if stack else None

        while index < stop:
            match = pattern.search(text, index, stop)
            end = match.start() if match else stop
            if text[index:end].strip():
                body = text[index:end]
                append(Text(html.unescape(body), self.line(index + len(body) - len(body.lstrip()))))
            if not match:
                break
            index, token = end, match.group()
            if token == "<!--":
                close = text.find("-->", index)
                index = stop if close < 0 else close + 3
            elif token == "<!":
                close = text.find(">", index)
                index = stop if close < 0 else close + 1
            elif token == "{{":
                close = text.find("}}", index)
                if close < 0:
                    self.fail("`}}` is missing", index)
                raw = text[index + 2:close]
                value = literal(raw)
                append(Expr(raw, raw.strip(), [], self.line(index)) if value is None else Text(value, self.line(index)))
                index = close + 2
            elif re.compile(r"\{\s*/[a-z]+\s*\}").match(text, index):  # {/if}
                index = text.find("}", index) + 1
            elif token == "{":
                close = self.script(index + 1, "}", [])
                raw = text[index + 1:close].strip()
                if raw and not raw.startswith(("#", ":", "/", "@const", "@debug", "/*")):
                    value = literal(raw)
                    append(Expr(raw, raw, [], self.line(index)) if value is None else Text(value, self.line(index)))
                index = close + 1
            elif token.startswith("</"):
                close = re.compile(r"</([^\s>]+)[^>]*>").match(text, index)
                if not close:
                    self.fail("unreadable end tag", index)
                for at in range(len(stack) - 1, -1, -1):
                    if stack[at].tag == close.group(1):
                        del stack[at:]
                        break
                index = close.end()
            else:
                node, index, closed = self.tag(index)
                if node.tag.lower() in ("script", "style") and not closed:
                    close = re.compile(rf"</{node.tag}\s*>", re.I).search(text, index)
                    index = close.end() if close else stop
                    continue
                _implied_ends(stack, node.tag)
                append(node)
                if not closed:
                    stack.append(node)
        return roots
