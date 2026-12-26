"""Pairs of text and background color that Tailwind classes put together: on one element, or a text color inside
an element of the same file that sets the background. Standard library only.

    for pair in pairs(text, kind): pair.fore, pair.back, pair.state, pair.dark, pair.line, pair.needed
"""

import re
from collections import namedtuple

import markup

Pair = namedtuple("Pair", "fore back state dark line needed split outer")
# fore and back: the class without `text-` or `bg-`. split: other classes hold for the dark theme. outer: the
# background comes from an element around it.
KINDS = {".tsx": "jsx", ".jsx": "jsx", ".vue": "vue", ".svelte": "svelte", ".html": "html"}
STRING = re.compile(r"""(["'`])([^"'`]{0,3000}?(?<![\w-])(?:text|bg)-[^"'`]{0,3000}?)\1""")
UTILITY = re.compile(r"!?((?:[\w@*&/.-]+(?:\[[^\]\s]*\])?[\w/-]*:|\[[^\]\s]*\]:)*)!?(text|bg)-((?:\[[^\]\s]+\]|\([^)\s]+\)|[a-zA-Z][\w.-]*)(?:/(?:\d+(?:\.\d+)?|\[[\d.]+%?\]))?)!?\Z")
STATES = {"hover", "focus", "focus-visible", "active", "aria-selected", "data-[state=active]", "data-[state=on]", "data-[state=checked]", "data-active", "aria-current"}
# Not a color, or a background that is no single color.
NOT_COLOR = re.compile(r"(?:xs|sm|base|lg|\d?xl|left|center|right|justify|start|end|wrap|nowrap|balance|pretty|ellipsis|clip|opacity-\d+|current|inherit|transparent|none|fixed|local|scroll|auto|cover|contain|"
                       r"top|bottom|repeat|no-repeat|repeat-[\w-]+|origin-\w+|clip-\w+|blend-\w+|shadow-[\w-]+)(?:/.*)?\Z")
PAINTED = re.compile(r"(?:^|[\s:])bg-(?:gradient|linear|radial|conic|\[(?:url|image|linear|radial|conic))|(?:^|[\s:])bg-clip-text|(?:^|[\s:])mix-blend")
OFF = re.compile(r"(?:^|\s)(?:cursor-not-allowed|pointer-events-none|sr-only|invisible|opacity-0|select-none)(?=\s|$)")
LARGE = re.compile(r"(?:^|\s)text-(?:[2-9]xl|\[(?:2[4-9]|[3-9]\d|\d{3})px\])(?=\s|$)")
BOLD_LARGE = re.compile(r"(?:^|\s)text-xl(?=\s|$)")


def read_classes(text):
    """{(state, dark): {"text": color, "bg": color}} for one class list, or None when it cannot be judged."""
    if PAINTED.search(text) or OFF.search(text):
        return None
    found, faded = {}, {}
    for word in text.split():
        match = UTILITY.match(word)
        fade = re.fullmatch(r"((?:[\w-]+:)*)(text|bg)-opacity-(\d+|\[[\d.]+%?\])", word)  # Tailwind 3: bg-red-500 bg-opacity-10
        if fade:
            faded[fade.group(1, 2)] = fade.group(3)
        if not match or NOT_COLOR.match(match.group(3)):
            continue
        variants = [v for v in re.findall(r"(?:\[[^\]]*\]|[^:\[])+", match.group(1)) if v]
        dark, rest = "dark" in variants, [v for v in variants if v != "dark"]
        if len(rest) > 1 or rest and rest[0] not in STATES:
            continue  # a breakpoint, a child, a pseudo-element
        place = found.setdefault((rest[0] if rest else "", dark), {})
        if place.get(match.group(2), match.group(3)) != match.group(3):
            return None  # two colors for the same thing: which one wins is decided elsewhere
        place[match.group(2)] = match.group(3)
    for (state, dark), place in found.items() if faded else ():
        for name, value in place.items():
            prefixes = [("dark:" if dark else "") + (f"{state}:" if state else ""), "dark:" if dark else "", f"{state}:" if state else "", ""]
            share = next((faded[p, name] for p in prefixes if (p, name) in faded), "100")
            if share != "100" and "/" not in value:
                place[name] = f"{value}/{share}"
    return found


def needed(text):
    return 3 if LARGE.search(text) or BOLD_LARGE.search(text) and re.search(r"font-(?:bold|extrabold|black)", text) else 4.5


def combine(own, around, size, line):
    """The pairs of one element; `around` is the class list of the element that paints the background, or None."""
    for state, dark in sorted({key for part in (own, around or {}) for key in part}):
        def look(part, name):
            for key in dict.fromkeys(((state, dark), ("", dark), (state, False), ("", False))):
                if name in part.get(key, {}):
                    return part[key][name], key
            return None, None
        fore, fore_key = look(own, "text")
        back, back_key = look(own, "bg")
        outer = back is None and bool(around)
        if outer:
            back, back_key = look(around, "bg")
        if fore and back and (state, dark) in (fore_key, back_key):  # else it is the pair of a simpler state
            yield Pair(fore, back, state, dark, line, size, any(key[1] for part in (own, around or {}) for key in part), outer)


def pairs(text, suffix):
    seen = set()
    for match in STRING.finditer(text):
        body = match.group(2)
        if re.search(r"[<>;{}=](?![^\[]*\])", re.sub(r"\[[^\]]*\]", "", body)):
            continue  # code between two strings
        own = read_classes(body)
        if own:
            line = text.count("\n", 0, match.start(2)) + 1
            for pair in combine(own, None, needed(body), line):
                seen.add(pair[:4] + (line,))
                yield pair
    kind = KINDS.get(suffix)
    if not kind or "text-" not in text:
        return
    try:
        tree = markup.read(text, kind)
    except (markup.MarkupError, RecursionError):
        return
    for node in markup.walk(tree.nodes):
        classes = node.static("class")
        if not node.native or not classes or "text-" not in classes:
            continue
        own = read_classes(classes)
        if not own or any("bg" in part for part in own.values()) or not has_text(node):
            continue
        around = painter(node)
        if around:
            for pair in combine(own, around, needed(classes), node.attrs["class"].line):
                if pair[:4] + (pair.line,) not in seen:
                    yield pair


def has_text(node):
    """Text or a value stands directly in it. An icon alone needs less contrast."""
    return any(isinstance(c, markup.Text) and re.search(r"\w", c.text) or isinstance(c, markup.Expr) and not c.nodes and not re.search(r"children|[iI]con|<", c.raw) for c in node.children)


def painter(node):
    """The class list of the nearest element around that paints a background, as far as this file shows it."""
    for outer in markup.ancestors(node):
        if not outer.tag:
            continue
        if not outer.native or outer.spread or "style" in outer.attrs or "class" in outer.attrs and outer.static("class") is None:
            return None
        classes = outer.static("class") or ""
        if re.search(r"(?:^|\s)(?:absolute|fixed|sticky)(?=\s|$)", classes) and "bg-" not in classes:
            return None  # lies over something else
        found = read_classes(classes)
        if found is None:
            return None
        if any("bg" in part for part in found.values()):
            return found if "bg" in found.get(("", False), {}) else None
    return None
