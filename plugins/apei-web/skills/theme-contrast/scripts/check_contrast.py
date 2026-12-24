#!/usr/bin/env python3
"""Checks the text and focus colors of a CSS theme against WCAG 2.2, in light, dark, and named themes.

    check_contrast.py [paths ...]                   stylesheets or folders (default: the current folder)
    check_contrast.py --pair muted-foreground card  one pair by name; repeatable, `fg bg` or `fg bg 3`
    check_contrast.py --pair "#767676" white        two colors, in any CSS notation; needs no file
    check_contrast.py --list                        every pair with its ratio, not only the failures
    check_contrast.py --base main                   only pairs whose colors this branch changed

Reads custom properties (:root, .dark, [data-theme], prefers-color-scheme, Tailwind v4 @theme, daisyUI themes)
rules that set color and background together, and Tailwind classes such as `bg-gray-100 text-gray-400`. A value that cannot be worked out is listed as not checked.
Standard library only, no network. Exit codes: 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with --strict),
2 = a requested pair could not be checked, or there was no pair to check.
"""

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import apei_report
import class_pairs
import colors
import css_rules
from tailwind_palette import PALETTE, STEPS

STYLES = {".css", ".pcss", ".scss", ".less", ".vue", ".svelte", ".astro", ".html"}
CODE = STYLES | {".tsx", ".jsx", ".ts", ".js", ".mdx", ".php", ".erb", ".blade", ".twig", ".hbs", ".ejs"}
SKIP = re.compile(r"\.min\.css$|(?:^|/)(?:__tests?__|tests?|fixtures?|dist|vendor|swagger-ui)/")
ROOT = re.compile(r":root|:host(?:\([^)]*\))?|html|body|\*|:scope|&", re.I)
THEME_WORD = re.compile(r"theme|mode|scheme|color|dark|light|contrast|appearance|palette|skin", re.I)
NOT_TEXT = re.compile(r"disabled|shadow|border|outline|icon|gradient|chart|selection|scrollbar|placeholder|hover-overlay|backdrop|overlay")
SECONDARY = r"(?:-(?:\d|primary|secondary|tertiary|default|base|body|main|normal|strong|muted|subtle|soft|dim|weak|high|low|heading|paragraph))*"
SURFACE = re.compile(r"--(?:color-)?(?:[a-z]{1,4}-)?(?:c-)?(?:background|bg|base-100|body-bg|bg-base|bg-default)")
WITHOUT_TEXT = re.compile(r"\b(?:progress|meter|svg|hr|img|canvas|switch|toggle|slider|thumb|track|dot|spinner|loader|icon|logo|avatar|image|thumbnail|arrow|caret|bullet)\b|type=.?(?:range|checkbox|radio|color|file)")
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\([^()]*(?:\([^()]*\)[^()]*)*\))*))?\)")


class Token:
    __slots__ = ("value", "path", "line")

    def __init__(self, value, path, line):
        self.value, self.path, self.line = value, path, line


def theme_of(rule):
    """The conditions under which a rule applies, as a frozenset of words such as {"dark"}; one set per
    selector. An empty set is the default theme. None: not a theme scope (a component, print, a state)."""
    base = set()
    for part in rule.context:
        low = part.lower()
        if low.startswith("@media"):
            found = re.search(r"prefers-color-scheme\s*:\s*(dark|light)", low)
            if found and not re.search(r"\bnot\b", low):
                base.add(found.group(1))
            elif not found and not re.fullmatch(r"@media\s+(?:screen|all)", low):
                return []
        elif low.startswith("@variant"):
            base.add(low.split()[-1])
        elif low.startswith("@supports") and "not" in low:
            return []
        elif low.startswith(("@keyframes", "@container", "@property", "@font-face", "@utility", "@starting-style", "@position")):
            return []
    if rule.context and rule.context[-1].lower().startswith("@plugin"):
        name = next((v.strip("\"' ") for n, v, _ in rule.declarations if n == "name"), "")
        return [frozenset({"theme " + name})] if name else []
    if not rule.selectors:
        return [frozenset(base)] if any(p.lower().startswith("@theme") for p in rule.context) else []
    return [found for found in (scope(s, base) for s in rule.selectors) if found is not None]


def scope(selector, base):
    words = set(base)
    text = re.sub(r":not\((?:[^()]|\([^()]*\))*\)", "", selector)
    text = re.sub(r":(?:where|is)\(((?:[^()]|\([^()]*\))*)\)", lambda m: css_rules.split_top(m.group(1))[0], text)
    if re.search(r":has\(|::|[>+~]", text):
        return None
    for word in re.findall(r":root|:host(?:-context)?(?:\([^)]*\))?|\.[\w-]+|\[[^\]]*\]|[\w-]+|\*|&|:[\w-]+", text):
        if ROOT.fullmatch(word):
            continue
        if word[0] == "[":
            pair = re.fullmatch(r"\[\s*([\w-]+)\s*(?:[~|^$*]?=\s*[\"']?([^\"'\]]*)[\"']?\s*[is]?\s*)?\]", word)
            if not pair or not THEME_WORD.search(pair.group(1)):
                return None
            words.add(plain(pair.group(2) or pair.group(1)))
        elif word[0] == ".":
            words.add(plain(word[1:]) if THEME_WORD.search(word) else "class " + word[1:])
        else:
            return None
    return frozenset(words)


def plain(name):
    """`dark`, `theme-dark`, `dark-mode`, and `darkTheme` are the same condition."""
    low = name.strip().lower()
    simple = re.sub(r"[-_]?(?:theme|mode|scheme|color)[-_]*", "", low)
    return simple if simple in ("dark", "light") else "theme " + low


class Sheet:
    """The custom properties of one file (or of all files, for looking up what a file does not define)."""

    def __init__(self):
        self.scopes = {}   # frozenset -> {name: Token}, in source order
        self.wrapped = {}  # name -> the color function that wraps its bare channels: hsl(var(--x))
        self.rules = []    # [(conditions, color, background, line, selector)]
        self.lines = []
        self.local = set()  # names that some component sets again for itself

    def tokens(self, theme):
        """All names under a theme: fewer conditions first, so that the more specific scope wins."""
        found = {}
        for key in sorted((k for k in self.scopes if k <= theme), key=len):
            found.update(self.scopes[key])
        return found


def read_sheet(path, text, shown):
    sheet = Sheet()
    sheet.lines = text.splitlines()
    blocks = [(text, 1)]
    if path.suffix.lower() not in (".css", ".pcss", ".scss", ".less"):
        blocks = [(m.group(1), text.count("\n", 0, m.start(1)) + 1) for m in re.finditer(r"<style\b[^>]*>(.*?)</style>", text, re.S | re.I)]
    for block, first in blocks:
        for match in re.finditer(r"\b(hsla?|rgba?|oklch|oklab|lab|lch)\(\s*var\(\s*(--[\w-]+)", block):
            sheet.wrapped[match.group(2)] = match.group(1).rstrip("a") if match.group(1) in ("hsla", "rgba") else match.group(1)
        for rule in css_rules.parse(block, slash_comments=path.suffix.lower() in (".scss", ".less")):
            own = [(n, v, first + line - 1) for n, v, line in rule.declarations if n.startswith("--")]
            themes = theme_of(rule) if own else []
            if own and len(themes) < len(rule.selectors):
                sheet.local |= {name for name, _, _ in own}
            for theme in themes:
                if any(w.startswith("class ") for w in theme) and len(own) < 4:
                    sheet.local |= {name for name, _, _ in own}  # one component changing a token or two for itself
                    continue
                scoped = sheet.scopes.setdefault(theme, {})
                for name, value, line in own:
                    scoped[name] = Token(re.sub(r"\s*!important$", "", value), shown, line)
            plain_ones = {n: (v, first + line - 1) for n, v, line in rule.declarations}
            back = plain_ones.get("background-color") or plain_ones.get("background")
            if "color" in plain_ones and back and rule.selectors and not WITHOUT_TEXT.search(re.split(r"[\s>+~]+", rule.selectors[0])[-1]) and not re.search(r"disabled|selection|::|\[aria-hidden", rule.selectors[0]) and "@media print" not in rule.context:
                whole = " ".join(rule.selectors[:1] + list(rule.context)).lower()
                theme = {"dark"} if re.search(r"dark", whole) else {"light"} if re.search(r"light", whole) else set()
                sheet.rules.append((frozenset(theme), plain_ones["color"][0], back[0], plain_ones["color"][1], rule.selectors[0]))
    return sheet


class Resolver:
    def __init__(self, tokens, wrapped, shared, dark):
        self.tokens, self.wrapped, self.shared, self.dark = tokens, wrapped, shared, dark

    def text(self, value, name="", depth=0):
        """Replaces every var() by its value."""
        if depth > 20:
            raise colors.Unknown("a circle of variables")

        def swap(match):
            token = self.tokens.get(match.group(1)) or self.shared.get(match.group(1))
            if token is None:
                if match.group(2):
                    return self.text(match.group(2).strip(), "", depth + 1)
                raise colors.Unknown(f"{match.group(1)} is not defined in these files")
            return self.text(token.value, match.group(1), depth + 1)
        return VAR.sub(swap, value)

    def color(self, value, name=""):
        """(r, g, b, a) or None when it is not a color."""
        text = self.text(value, name).strip()
        text = re.sub(r"\s*!important$", "", text)
        bare = re.fullmatch(r"([\d.]+(?:deg)?)[\s,]+([\d.]+%?)[\s,]+([\d.]+%?)(\s*/\s*[\d.]+%?)?", text)
        if bare:
            kind = "hsl" if bare.group(2).endswith("%") and bare.group(3).endswith("%") else self.wrapped.get(name)
            if not kind:
                return None
            text = f"{kind}({' '.join(bare.group(1, 2, 3))}{bare.group(4) or ''})"
        elif "gradient(" in text or "url(" in text:
            return None
        return colors.parse(text, self.dark)


def pairs_for(names):
    """[(foreground, background, needed ratio, kind)] from the naming habits of shadcn/ui, Material, daisyUI,
    and `text`/`bg` prefixes."""
    found = {}

    def add(fg, bg, needed=4.5, kind="text"):
        if fg in names and bg in names and fg != bg and not NOT_TEXT.search(fg):
            found.setdefault((fg, bg), (needed, kind))

    def first(*options):
        return next((o for o in options if o in names), "")

    for name in names:
        stem = re.sub(r"-(?:foreground|content|fg|on)$", "", name)
        if stem in ("-", "--color") and name.endswith("foreground"):
            add(name, name[:-10] + "background")
        elif name.endswith("-foreground"):
            add(name, first(stem, stem + "-background", stem + "-bg"))
            if stem.endswith("muted"):  # gray text is mostly used on the page and on cards, not on the muted surface
                add(name, stem[:-5] + "background")
                add(name, stem[:-5] + "card")
        elif name.endswith("-content") and stem + "-100" in names:
            for step in ("-100", "-200", "-300"):
                add(name, stem + step)
        elif name.endswith("-content"):
            add(name, stem)
        elif re.search(r"(?:^--|-)on-[a-z]", name):
            head, _, tail = name.rpartition("on-") if name.count("on-") == 1 else name.partition("on-")
            add(name, first(head + tail, re.sub(r"-variant$", "", head + tail)))
        elif re.search(r"(?:^--|-)destructive$", name) and name + "-foreground" not in names:
            add(name, name[:-11] + "background")
        elif re.search(r"(?:^--|-)ring$", name):
            add(name, name[:-4] if name[:-4].endswith("sidebar") else name[:-4] + "background", 3, "focus ring")
        elif re.search(r"[a-z\d]-(?:contrast|inverse)$", name):  # Radix Themes, Bootstrap, Pico: the text on a filled surface
            stem = re.sub(r"-(?:contrast|inverse)$", "", name)
            add(name, first(stem + "-bg", stem + "-background", stem + "-9", stem))
        elif name.endswith("-fg") and name[:-3] + "-contrast" in names:
            continue  # with a separate contrast color, X-fg is text on the page
        elif name.endswith("-color") and name[:-6] + "-bg" in names:  # Bootstrap: --bs-btn-color on --bs-btn-bg
            add(name, name[:-6] + "-bg")
        elif name != "--text-base":  # a font size in Tailwind
            part = re.fullmatch(r"(--(?:[\w-]*?-)?)(text|fg)((?:-color)?)(%s)" % SECONDARY, name)
            if part:
                head, _, color_word, _ = part.groups()
                for word in ("bg", "background"):
                    base = next((o for o in (head + word + color_word + s for s in ("", "-default", "-primary", "-base", "-body", "-1", "-color")) if o in names), "")
                    if base:
                        add(name, base)
                        break
    return found


def theme_name(theme):
    words = sorted(w.removeprefix("theme ").removeprefix("class ") for w in theme)
    return " + ".join(words) if words else "default"


def cut(ratio):
    """Two decimals, never rounded up: 4.499 is not 4.5."""
    return f"{int(ratio * 100 + 1e-9) / 100:.2f}"


class Check:
    def __init__(self, report, args, shared, wrapped, added):
        self.report, self.args, self.shared, self.wrapped, self.added = report, args, shared, wrapped, added
        self.table, self.unknown, self.asked, self.unproven = [], {}, set(), []

    def sheet(self, sheet, shown):
        done = {}
        order = sorted(sheet.scopes, key=lambda t: (len(t), sorted(t)))
        for theme in order:
            tokens = sheet.tokens(theme)
            resolver = Resolver(tokens, {**self.wrapped, **sheet.wrapped}, self.shared, "dark" in theme or "theme dark" in theme)
            wanted = {pair: rule for pair, rule in pairs_for(tokens).items()} if not self.args.only else {}
            for given in self.args.pair:
                names = [self.full_name(n, tokens) or (n if literal(n) else "") for n in given[:2]]
                if all(names) and any(n.startswith("--") for n in names):
                    tokens.update({n: Token(n, "", 0) for n in names if not n.startswith("--")})
                    wanted[tuple(names)] = (float(given[2]) if len(given) > 2 else 4.5, "asked")
                    self.asked.add(tuple(given[:2]))
            surface = min((n for n in tokens if SURFACE.fullmatch(n)), key=len, default="")
            for (fg, bg), (needed, kind) in sorted(wanted.items(), key=lambda item: (item[0][0].startswith("--color-"), item[0])):
                own = sheet.scopes[theme]
                try:
                    front, back = resolver.color(tokens[fg].value, fg), resolver.color(tokens[bg].value, bg)
                    if back and back[3] < 1:
                        below = resolver.color(tokens[surface].value, surface) if surface and surface != bg else None
                        if not below or below[3] < 1:
                            raise colors.Unknown("the background is see-through and what lies below is not known")
                        back = colors.over(back, below)
                except (colors.Unknown, RecursionError) as error:
                    if kind == "asked" or fg in own or bg in own or not theme:
                        self.unknown.setdefault((fg, bg), (tokens[fg], str(error), kind, theme))
                    continue
                if not front or not back:
                    continue
                shape = colors.over(front, back)
                same = (re.sub(r"^--(?:color-)?", "", fg), re.sub(r"^--(?:color-)?", "", bg), colors.hexadecimal(shape), colors.hexadecimal(back))
                if same in done:
                    continue
                done[same] = True
                place = own.get(fg) or own.get(bg) or (tokens[fg] if tokens[fg].path else tokens[bg])
                self.judge(sheet, theme, fg, bg, front, back, shape, needed, kind, place)
        if not self.args.only:
            for theme, front, back, line, selector in sheet.rules:
                self.rule(sheet, shown, theme, front, back, line, selector)

    def literals(self, given):
        """A pair of two color values: no stylesheet is involved."""
        needed = float(given[2]) if len(given) > 2 else 4.5
        front, back = literal(given[0]), literal(given[1])
        self.asked.add(tuple(given[:2]))
        if back[3] < 1:
            self.report.skip(" on ".join(given[:2]), "the background is see-through; mix it with what lies below first")
            return
        self.report.checked += 1
        shape = colors.over(front, back)
        ratio = colors.contrast(shape, back)
        self.table.append(("any", given[0], given[1], ratio, needed))
        if ratio >= needed:
            self.report.note(f"{given[0]} on {given[1]} is {cut(ratio)}:1, which passes {needed:g}:1.")
            return
        text, base = ("", "") if front[3] < 1 else (colors.nearest(shape, back, needed, given[0])[0], colors.nearest(back, shape, needed, given[1])[0])  # a see-through text color changes with its background
        fix = " or ".join(part for part in (f"text {text}" if text else "", f"background {base}" if base else "") if part)
        self.report.add("HIGH", "contrast", "", 0, f"{given[0]} on {given[1]} is {cut(ratio)}:1. It needs {needed:g}:1" + (" (WCAG 1.4.3)." if needed == 4.5 else ".")
                        + (f" Passes with {fix}." if fix else ""), f"{colors.hexadecimal(shape)} on {colors.hexadecimal(back)}")

    @staticmethod
    def full_name(name, tokens):
        name = name if name.startswith("--") else "--" + name
        return name if name in tokens else "--color-" + name[2:] if "--color-" + name[2:] in tokens else ""

    def judge(self, sheet, theme, fg, bg, front, back, shape, needed, kind, place):
        self.report.checked += 1
        ratio = colors.contrast(shape, back)
        self.table.append((theme_name(theme), fg, bg, ratio, needed))
        if ratio >= needed or not self.wanted(place):
            return
        if kind != "asked":
            self.unproven.append((len(self.report.findings), fg))
        severity = "HIGH" if kind == "asked" or (kind == "text" and ratio < 3) else "MEDIUM"
        if ratio < 1.005 and kind == "text":
            severity = "MEDIUM"
        if kind == "focus ring":
            why = "A focus ring needs 3:1 against what is next to it (WCAG 1.4.11), or keyboard users do not see where they are."
        elif ratio < 1.005 and kind == "text":
            why = "Both names have the same value: text drawn with this pair is invisible, unless they are never used together."
        elif ratio < 3 or kind == "asked":
            why = f"It needs {needed:g}:1" + (" (WCAG 1.4.3)." if needed == 4.5 else ".") + (" Even large text needs 3:1." if needed == 4.5 and ratio < 3 else "")
        else:
            why = "Normal text needs 4.5:1; 3:1 is enough only from 24px, or 18.66px bold (WCAG 1.4.3)."
        fix = self.suggest(sheet, theme, fg, bg, front, shape, back, needed)
        self.report.add(severity, "contrast", place.path, place.line,
                        f"{fg} on {bg} is {cut(ratio)}:1 in the {theme_name(theme)} theme. {why}{fix}",
                        f"{colors.hexadecimal(shape)} on {colors.hexadecimal(back)}", sheet.lines)

    def suggest(self, sheet, theme, fg, bg, front, shape, back, needed):
        """The smallest change that passes, on the side where it is smaller, in the notation of the file."""
        tokens = sheet.tokens(theme)
        resolver = Resolver(tokens, {**self.wrapped, **sheet.wrapped}, self.shared, "dark" in theme or "theme dark" in theme)
        options = []
        for name, color, other in ((fg, shape, back), (bg, back, shape)):
            if name not in tokens or front[3] < 1:  # a see-through color is not repaired by its lightness alone
                continue
            try:
                sample = resolver.text(tokens[name].value, name)
            except (colors.Unknown, RecursionError):
                sample = ""
            text, moved = colors.nearest(color, other, needed, sample)
            if text and not (name == bg and SURFACE.fullmatch(bg) and options):  # nobody changes the page for one ring
                options.append((moved, name, text))
        options.sort()
        if not options:
            return ""
        moved, name, text = options[0]
        alias = VAR.fullmatch(tokens[name].value.strip())
        return f" Smallest change that passes: {alias.group(1) if alias and alias.group(1) in tokens else name}: {text}" + (f" (or {options[1][1]}: {options[1][2]})" if len(options) > 1 and options[1][0] <= 0.25 else "") + "."

    def wanted(self, place):
        return self.added is None or place.line in self.added.get(place.path, {})

    def reached(self, text, tokens, depth=0):
        """Every variable that a value uses, directly or through other variables."""
        found = set()
        for name, _ in VAR.findall(text):
            token = tokens.get(name) or self.shared.get(name)
            found |= {name} | (self.reached(token.value, tokens, depth + 1) if token and depth < 10 else set())
        return found

    def rule(self, sheet, shown, theme, front, back, line, selector):
        """color and background in the same rule."""
        if not self.wanted(Token("", shown, line)):
            return
        tokens = sheet.tokens(theme)
        resolver = Resolver(tokens, {**self.wrapped, **sheet.wrapped}, self.shared, "dark" in theme)
        layers = re.sub(r"\b(?:no-repeat|repeat|fixed|scroll|center|padding-box|border-box|none|0 0)\b", " ", back).strip()
        used = set(VAR.findall(front + " " + back)) and self.reached(front + " " + back, tokens)
        if used & self.local:
            return  # the value depends on where the element stands
        try:
            one, two = resolver.color(front), resolver.color(layers)
        except (colors.Unknown, RecursionError):
            return
        if not one or not two or two[3] < 1 or one[3] == 0:
            return
        self.report.checked += 1
        shape = colors.over(one, two)
        ratio = colors.contrast(shape, two)
        self.table.append((theme_name(theme), selector[:40], "its background", ratio, 4.5))
        if ratio >= 4.5 or ratio < 1.05:  # the same color twice hides something on purpose
            return
        better = colors.nearest(shape, two, 4.5)[0]
        self.report.add("HIGH" if ratio < 3 else "MEDIUM", "contrast-rule", shown, line,
                        f"`{selector[:60]}` sets text at {cut(ratio)}:1 on its own background. Normal text needs 4.5:1, large text 3:1 (WCAG 1.4.3)."
                        + (f" Nearest text color that passes: {better}." if better else ""),
                        f"{colors.hexadecimal(shape)} on {colors.hexadecimal(two)}", sheet.lines)


def literal(text):
    """The color that this text is by itself, or None: `#777`, `white`, `oklch(0.5 0 0)`."""
    try:
        return colors.parse(text)
    except (colors.Unknown, ValueError):
        return None


def app_of(path):
    """`apps/web` for a file in a repository with several applications, else ""."""
    found = re.search(r"(?:^|/)(apps/[^/]+)/", path)
    return found.group(1) if found else ""


class ClassPairs:
    """Judges Tailwind classes: which color a class name means in this project, in the default and the dark theme."""

    def __init__(self, check, sheets, roots):
        self.check, self.found, self.memory = check, {}, {}
        self.sheets = [(app_of(shown), sheet) for shown, sheet in sheets if any(name.startswith("--") for scope_ in sheet.scopes.values() for name in scope_)]
        self.dark = any("dark" in theme for _, sheet in self.sheets for theme in sheet.scopes)
        self.own_palette = any(re.fullmatch(r"--color-(?:\*)", name) for _, sheet in self.sheets for scope_ in sheet.scopes.values() for name in scope_)
        self.replaced = set()  # families that a Tailwind 3 configuration defines anew
        for root in roots:
            for path in [*Path(root).glob("tailwind.config.*"), *Path(root).glob("*/tailwind.config.*"), *Path(root).glob("*/*/tailwind.config.*")]:
                if "node_modules" not in path.parts:
                    self.replaced |= set(re.findall(r"[\"']?([a-z]+)[\"']?\s*:", apei_report.read_text(path, 500_000) or ""))

    def color(self, name, dark, app=""):
        key = name, dark, app
        if key not in self.memory:
            self.memory[key] = self.look_up(name, dark, app)
        return self.memory[key]

    def look_up(self, name, dark, app):
        base, _, alpha = name.partition("/") if not name.startswith("[") else (name, "", "")
        theme, values = frozenset({"dark"} if dark else ()), set()
        inner = re.fullmatch(r"\[(?:color:)?(.+)\]|\((--.+)\)", base)
        if inner:
            text = (inner.group(1) or inner.group(2)).replace("_", " ")
            wanted = [text if not text.startswith("--") else f"var({text})"]
        else:
            wanted = [f"var(--color-{base})", f"var(--{base})"]
        for home, sheet in self.sheets:
            if home and app and home != app:
                continue  # apps/web says nothing about the colors of apps/mobile
            tokens = sheet.tokens(theme)
            for value in wanted:
                bare = VAR.fullmatch(value)
                if bare and bare.group(1) not in tokens:
                    continue
                try:
                    found = Resolver(tokens, {**self.check.wrapped, **sheet.wrapped}, self.check.shared, dark).color(value, bare.group(1) if bare else "")
                except (colors.Unknown, RecursionError):
                    return None
                if found:
                    values.add(found)
                    break
        if not values and inner and "--" not in base:
            found = literal(wanted[0])
            values = {found} if found else set()
        if not values and not self.own_palette and base.split("-")[0] not in self.replaced and base in PALETTE:
            values = {colors.parse(PALETTE[base])}
        if len(values) != 1:
            return None  # unknown, or two stylesheets disagree
        red, green, blue, opacity = values.pop()
        share = re.fullmatch(r"\[?([\d.]+)(%?)\]?", alpha) if alpha else None
        return red, green, blue, opacity * (float(share.group(1)) / (1 if alpha.startswith("[") and not share.group(2) else 100) if share else 1)

    def read(self, path, shown, text):
        lines = text.splitlines()
        for pair in class_pairs.pairs(text, path.suffix.lower()):
            if not self.check.wanted(Token("", shown, pair.line)) or apei_report.allow_reason(lines, pair.line):
                continue
            for dark in ([True] if pair.dark else [False] if pair.split or not self.dark else [False, True]):
                self.judge(pair, dark, shown)

    def judge(self, pair, dark, shown):
        app = app_of(shown)
        front, back = self.color(pair.fore, dark, app), self.color(pair.back, dark, app)
        if not front or not back:
            return
        see_through = back[3] < 1
        if see_through:
            below = self.color("background", dark, app) or self.color("base-100", dark, app)
            if not below or below[3] < 1:
                return  # what lies below is not known
            back = colors.over(back, below)
        shape = colors.over(front, back)
        ratio = colors.contrast(shape, back)
        key = pair.fore, pair.back, pair.state, dark and (pair.dark or front != self.color(pair.fore, False, app) or back != self.color(pair.back, False, app)), pair.needed, pair.outer, app
        entry = self.found.setdefault(key, [ratio, shape, back, see_through or front[3] < 1, []])
        entry[4].append((shown, pair.line))

    def finish(self):
        done = {(re.sub(r"^--(?:color-)?", "", fg), re.sub(r"^--(?:color-)?", "", bg), theme) for theme, fg, bg, _, _ in self.check.table}
        for (fore, back, state, dark, needed, outer, _), (ratio, shape, base, mixed, places) in self.found.items():
            theme = "dark" if dark else "default"
            if (fore, back, theme) in done:
                continue  # the pair of tokens was judged already
            self.check.report.checked += 1
            self.check.table.append((theme, f"text-{fore}", f"bg-{back}", ratio, needed))
            if ratio >= needed or ratio < 1.05:  # the same color twice hides something on purpose
                continue
            prefix = ("dark:" if dark else "") + (f"{state}:" if state else "")
            step = step_that_passes(fore, base, needed)
            color = "" if step or mixed else colors.nearest(shape, base, needed)[0]
            others = len(set(places)) - 1
            self.check.report.add(
                "HIGH" if ratio < 3 and not mixed else "MEDIUM", "contrast-class", *places[0],
                f"text-{fore} {'inside an element with' if outer else 'on'} bg-{back} is {cut(ratio)}:1" + (f" ({prefix.rstrip(':').replace(':', ', ')})" if prefix else "")
                + f". Text of this size needs {needed:g}:1 (WCAG 1.4.3)" + ("; an icon alone needs 3:1." if needed > 3 <= ratio else ".") + (f" Passes with text-{step}." if step else f" Nearest text color that passes: {color}." if color else "")
                + (f" The same pair stands in {others} more place{'s' if others > 1 else ''}." if others > 0 else ""), f"{colors.hexadecimal(shape)} on {colors.hexadecimal(base)}")


def step_that_passes(name, back, needed):
    """The nearest step of the same Tailwind family, such as gray-600 for gray-400."""
    family, _, step = name.partition("/")[0].rpartition("-")
    if not family or not step.isdigit() or name not in PALETTE:
        return ""
    ranked = sorted(STEPS, key=lambda other: abs(STEPS.index(other) - STEPS.index(int(step))))
    return next((f"{family}-{other}" for other in ranked if colors.contrast(colors.parse(PALETTE[f"{family}-{other}"]), back) >= needed), "")


def used_names(places, wanted):
    """Which of the token names appear in markup, scripts, or rules, not counting where they are defined or renamed."""
    found, stems = set(), {name: re.sub(r"^--(?:color-)?", "", name) for name in wanted}
    if not stems:
        return found
    pattern = re.compile(r"(?<![\w-])(?:--(?:color-)?|(?:[a-z]+-)+?)(%s)(?![\w-])(?!\s*:)" % "|".join(sorted(map(re.escape, set(stems.values())), key=len, reverse=True)))
    for path in places:
        text = apei_report.read_text(path, 2_000_000) or ""
        if path.suffix.lower() in STYLES:
            text = re.sub(r"--[\w-]+\s*:\s*var\(\s*--[\w-]+\s*\)\s*;", "", text)
        found |= {match.group(1) for match in pattern.finditer(text)}
        if len(found) == len(set(stems.values())):
            break
    return {name for name, stem in stems.items() if stem in found}


def palette_file(root):
    """The default Tailwind v4 palette, when the package is installed in the project."""
    for folder in (root, *root.resolve().parents[:3]):
        path = Path(folder) / "node_modules" / "tailwindcss" / "theme.css"
        if path.is_file():
            return path
    return None


def main():
    parser = argparse.ArgumentParser(description="Checks the text and focus colors of a CSS theme against WCAG 2.2 in every theme it defines.")
    parser.add_argument("paths", nargs="*", default=["."], help="stylesheets or folders (default: the current folder)")
    parser.add_argument("--pair", nargs="+", action="append", default=[], metavar="COLOR", help="foreground, background, and optionally the needed ratio (default 4.5); each is a token name or a color such as #767676")
    parser.add_argument("--only", action="store_true", help="check only the pairs given with --pair")
    parser.add_argument("--list", action="store_true", help="also print the ratio of every pair")
    parser.add_argument("--base", metavar="REF", help="only report pairs whose colors changed since the merge base with REF")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    for pair in args.pair:
        if len(pair) not in (2, 3) or (len(pair) == 3 and not re.fullmatch(r"\d+(?:\.\d+)?", pair[2])):
            parser.error("--pair takes a foreground, a background, and optionally a ratio: --pair muted-foreground card 4.5")
    report = apei_report.Report("theme-contrast", "pair")
    if args.pair and args.paths == ["."] and all(literal(name) for pair in args.pair for name in pair[:2]):
        args.paths = []  # two colors to compare; the folder does not matter
    sheets, everywhere, wrapped, added, places, markup_files = [], {}, {}, None, [], []
    for given in args.paths:
        root = Path(given)
        if not root.exists():
            report.skip(given, "does not exist")
            continue
        folder = root if root.is_dir() else root.parent
        if args.base:
            changed = apei_report.added_lines(folder, args.base)
            if changed is None:
                report.skip(given, f"git cannot compare with {args.base}")
                continue
            added = {**(added or {}), **{(n if given == "." else (folder / n).as_posix()): lines for n, lines in changed.items()}}
        names = apei_report.walk(root, args.exclude) if root.is_dir() else [root.name]
        if root.is_dir():
            places += [folder / n for n in names if Path(n).suffix.lower() in CODE and not SKIP.search(n)]
        for name in names:
            path = folder / name
            if path.suffix.lower() in CODE - {".css", ".pcss", ".scss", ".less"} and not (root.is_dir() and (SKIP.search(name) or re.search(r"[.-](?:test|spec|stories)\.", name))):
                markup_files.append((path, name if given == "." else path.as_posix()))
            if path.suffix.lower() not in STYLES or (root.is_dir() and SKIP.search(name)):
                continue
            text = apei_report.read_text(path, 5_000_000)
            shown = name if given == "." else path.as_posix()
            if text is None:
                report.skip(shown, "not readable as text, or larger than 5 MB")
                continue
            if "--" in text or "background" in text:
                sheets.append((shown, read_sheet(path, text, shown)))
        palette = palette_file(folder)
        if palette:
            sheet = read_sheet(palette, apei_report.read_text(palette) or "", palette.as_posix())
            everywhere.update({name: [token] for name, token in sheet.tokens(frozenset()).items()})
    for _, sheet in sheets:
        wrapped = {**sheet.wrapped, **wrapped}
        for name, token in sheet.scopes.get(frozenset(), {}).items():
            everywhere.setdefault(name, []).append(token)
    shared = {name: tokens[0] for name, tokens in everywhere.items() if len({t.value for t in tokens}) == 1}
    check = Check(report, args, shared, wrapped, added)
    check.local = set().union(*(sheet.local for _, sheet in sheets)) if sheets else set()
    for shown, sheet in sheets:
        check.sheet(sheet, shown)
    if check.unproven and any(p.suffix.lower() not in (".css", ".pcss", ".scss", ".less") for p in places):
        used = used_names(places, {fg for _, fg in check.unproven})
        if used:  # a design-token package without any markup uses none of its tokens
            for index, fg in check.unproven:
                if fg not in used and index < len(report.findings):
                    report.findings[index]["severity"] = "LOW"
                    report.findings[index]["message"] += f" Nothing in the files read here uses {fg}; delete it if that is so."
    if not args.only and args.paths:
        classes = ClassPairs(check, sheets, [p if Path(p).is_dir() else Path(p).parent for p in args.paths if Path(p).exists()])
        for path, shown in markup_files:
            text = apei_report.read_text(path, 2_000_000)
            if text and "text-" in text and "bg-" in text:
                classes.read(path, shown, text)
        classes.finish()
    for given in args.pair:
        if tuple(given[:2]) not in check.asked and literal(given[0]) and literal(given[1]):
            check.literals(given)
        if tuple(given[:2]) not in check.asked:
            report.skip(" on ".join(given[:2]), "no file defines both of these names in the same theme, and they are not two color values")
    for (fg, bg), (token, why, kind, theme) in sorted(check.unknown.items()):
        report.skip(f"{token.path}:{token.line}", f"{fg} on {bg} ({theme_name(theme)}): {why}", incomplete=kind == "asked")
    if args.list:
        report.notes += [f"  {cut(ratio):>6}:1  needs {needed:g}  {fg} on {bg}  ({theme})" for theme, fg, bg, ratio, needed in sorted(check.table, key=lambda r: r[3])]
    if not args.base and not report.checked and not report.incomplete:
        report.note("No pair of text and background colors was found. Name one with --pair <foreground> <background>.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
