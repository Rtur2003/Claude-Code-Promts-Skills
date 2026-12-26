#!/usr/bin/env python3
"""Lists the design decisions that a project already made, and what a change adds next to them.

    design_inventory.py [folder]            colors, type sizes, spacing, corners, shadows, fonts, and components in use
    design_inventory.py --base main         only what this branch adds: raw colors where a token exists, new sizes, new steps

Reads CSS (custom properties, declarations) and Tailwind classes in markup. It counts; it does not judge taste.
Exit codes: 0 = read (findings here are MEDIUM or LOW), 1 = a MEDIUM finding with --strict, 2 = nothing to read.
Standard library only, no network.
"""

import argparse
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

sys.dont_write_bytecode = True

import apei_report
import colors
import css_rules

SHEETS = {".css", ".pcss", ".scss", ".less"}
MARKUP = {".tsx", ".jsx", ".vue", ".svelte", ".html", ".astro", ".js", ".ts", ".mdx", ".erb", ".php", ".hbs"}
SKIP = re.compile(r"\.min\.|(?:^|/)(?:__tests?__|tests?|e2e|fixtures?|dist|build|vendor|public|static|coverage|emails?|stories)/|\.(?:test|spec|stories|config)\.")
Use = namedtuple("Use", "kind value path line")  # kind: color, size, space, corner, shadow, font

COLOR_WORDS = "bg|text|border|ring|fill|stroke|from|via|to|outline|divide|accent|decoration|caret|shadow|placeholder"
CLASS = re.compile(r"(?<![\w-])!?((?:[\w@*&/.-]+(?:\[[^\]\s]*\])?[\w/-]*:)*)-?(%s|p[xytrbse]?|m[xytrbse]?|gap(?:-[xy])?|space-[xy]|rounded(?:-(?:[trblse]|[trbl][lr]|[se][se]))?)(?:-(\[[^\]\s]+\]|\([^)\s]+\)|[a-zA-Z0-9.]+(?:-[a-zA-Z0-9.]+)*(?:/\d+)?))?(?![\w-])" % COLOR_WORDS)
STRING = re.compile(r"""(["'`])((?:(?!\1)[^\\]|\\.)*?)\1""", re.S)
SIZES = re.compile(r"(?:xs|sm|base|lg|\d?xl)\Z")
CORNERS = re.compile(r"(?:none|xs|sm|md|lg|\d?xl|full)?\Z")
SHADOWS = re.compile(r"(?:none|\d?xs|sm|md|lg|\d?xl|inner)?\Z")
STEP = re.compile(r"(?:\d+(?:\.\d+)?|px|auto|reverse)\Z")
LENGTH = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:px|rem|em)\b")
NOT_NAMES = re.compile(r"(?:left|center|right|justify|start|end|wrap|nowrap|balance|pretty|ellipsis|clip|none|solid|dashed|dotted|double|collapse|separate|transparent|current|inherit|auto|cover|contain|fixed|local|scroll|repeat|no-repeat|"
                       r"top|bottom|[xytrblse]|\d+|[xytrblse]-.*|opacity-\d+|offset-.*|inset.*|gradient-.*|linear-.*|radial.*|conic.*|clip-.*|blend-.*|origin-.*|underline|truncate|shadow.*|hidden|visible)\Z")
# class names that can be a color; "text-uuid" or "border-box" cannot
ROLE = re.compile(r"(?:white|black|primary|secondary|tertiary|accent|muted|destructive|background|foreground|surface|card|popover|border|input|ring|success|warning|danger|error|info|brand|sidebar|chart|base|neutral|on)(?:-.*)?\Z|.*-\d{2,3}\Z")


GENERIC = re.compile(r"(?:serif|sans-serif|monospace|system-ui|ui-[\w-]+|cursive|fantasy|math|emoji|-apple-system|BlinkMacSystemFont)\Z")


def read_uses(text, name):
    """Every design value that a file uses, in order."""
    suffix = Path(name).suffix.lower()
    if suffix in SHEETS:
        yield from read_css(text, name, 1, suffix)
        return
    for block in re.finditer(r"<style\b[^>]*>(.*?)</style>", text, re.S | re.I) if suffix in (".vue", ".svelte", ".html", ".astro") else ():
        yield from read_css(block.group(1), name, text.count("\n", 0, block.start(1)) + 1, ".css")
    for number, line in enumerate(text.split("\n"), 1):
        if not re.search(r"[-#]|rounded|(?:rgb|hsl|oklch)a?\(", line):
            continue
        for match in STRING.finditer(line) if line.count('"') + line.count("'") + line.count("`") > 1 else [re.match(r"()(.*)", line)]:
            body = match.group(2)
            if re.search(r"[;{}<>=](?![^\[]*\])", re.sub(r"\[[^\]]*\]", "", body)) and not re.match(r"[\w-]+\s*:", body):
                continue
            yield from read_classes(body, name, number)
        for style in re.finditer(r"""\b(?:color|background|backgroundColor|borderColor|background-color|border-color|fill|stroke)\s*[:=]\s*\{?\s*["']?(#[0-9a-fA-F]{3,8}|(?:rgb|hsl|oklch)a?\([^)"']*\))""", line):
            if not re.search(r"<(?:path|circle|rect|g|svg|stop|ellipse|polygon|line)\b", line):
                yield Use("color", style.group(1), name, number)


def read_classes(body, name, number):
    for match in CLASS.finditer(body):
        kind, value = match.group(2), match.group(3) or ""
        if kind.startswith("rounded"):
            if CORNERS.match(value) or value.startswith(("[", "(")):
                yield Use("corner", "rounded" + (f"-{value}" if value else ""), name, number)
        elif re.match(r"(?:[pm][xytrbse]?|gap|space)(?:-|\Z)", kind):
            if STEP.match(value) or re.match(r"\[-?[\d.]+(?:px|rem|em)\]", value):
                if value not in ("auto", "reverse", "0"):
                    yield Use("space", value, name, number)
        elif kind == "text" and (SIZES.match(value.split("/")[0]) or re.match(r"\[(?:length:)?-?[\d.]+(?:px|rem|em)", value)):
            yield Use("size", "text-" + value.split("/")[0], name, number)
        elif kind == "shadow" and SHADOWS.match(value):
            yield Use("shadow", "shadow" + (f"-{value}" if value else ""), name, number)
        elif value and re.match(r"\[(?:color:)?(?:#|rgb|hsl|oklch)", value):
            yield Use("color", value.strip("[]").removeprefix("color:").replace("_", " "), name, number)
        elif value and not value.startswith(("[", "(")) and not NOT_NAMES.match(value) and not re.match(r"\d", value):
            yield Use("color", value.split("/")[0], name, number)


def read_css(text, name, first, suffix):
    for rule in css_rules.parse(text, slash_comments=suffix in (".scss", ".less")):
        for prop, value, line in rule.declarations:
            at, value = first + line - 1, re.sub(r"\s*!\s*important", "", value)
            if prop.startswith(("--", "$", "@")) or "@font-face" in " ".join(rule.context):
                continue
            if prop in ("color", "background", "background-color", "border-color", "fill", "stroke", "outline-color") or prop in ("border", "outline") and "#" in value:
                for found in re.findall(r"var\(\s*(--[\w-]+)|(#[0-9a-fA-F]{3,8}\b|(?:rgb|hsl|oklch|oklab|hwb)a?\([^()]*\))", value):
                    yield Use("color", found[0] or found[1], name, at)
            elif re.search(r"var\(|calc\(|env\(|[$@{]|\b(?:inherit|initial|unset|none)\b", value) and prop != "font-family":
                continue  # a token, or no value of its own
            elif prop == "font-size":
                yield Use("size", " ".join(value.split()), name, at)
            elif re.fullmatch(r"(?:padding|margin|gap|row-gap|column-gap)(?:-[a-z-]+)?", prop):
                yield from (Use("space", v.lstrip("-"), name, at) for v in LENGTH.findall(value))
            elif prop == "border-radius":
                yield Use("corner", " ".join(value.split()), name, at)
            elif prop == "box-shadow":
                yield Use("shadow", " ".join(value.split())[:60], name, at)
            elif prop == "font-family" and not re.match(r"var\(|[$@]|(?:inherit|initial|unset)\b", value.strip()):
                yield Use("font", value.split(",")[0].strip("\"' "), name, at)


def tokens_of(sheets):
    """{name: [(where, value, path, line)]} of custom properties. `where` is "dark" or empty."""
    found = {}
    for name, text in sheets:
        for rule in css_rules.parse(text, slash_comments=not name.endswith(".css")):
            where = "dark" if "dark" in (" ".join(rule.selectors) + " ".join(rule.context)).lower() else ""
            for prop, value, line in rule.declarations:
                if prop.startswith("--") and "*" not in prop:
                    found.setdefault(prop, []).append((where, value, name, line))
    return found


def as_color(text):
    text = text.strip()
    if re.fullmatch(r"[\d.]+(?:deg)?\s+[\d.]+%\s+[\d.]+%", text):
        text = f"hsl({text})"
    try:
        found = colors.parse(text)
    except (colors.Unknown, ValueError):
        return None
    return colors.hexadecimal(found) if found and found[3] == 1 else None


def listed(counter, most=14):
    text = ", ".join(f"{value} {count}" for value, count in counter.most_common(most))
    return text + (f", and {len(counter) - most} more" if len(counter) > most else "") if counter else "none found"


def inventory(uses, tokens, names, texts):
    """The lines of the overview."""
    by_kind = {kind: Counter(u.value for u in uses if u.kind == kind) for kind in ("color", "size", "space", "corner", "shadow", "font")}
    is_raw = lambda v: bool(re.match(r"#|(?:rgb|hsl|oklch|oklab|hwb)a?\(", v))
    named = Counter({v: c for v, c in by_kind["color"].items() if not is_raw(v)})
    raw = Counter({v: c for v, c in by_kind["color"].items() if is_raw(v)})
    painted = {name: places for name, places in tokens.items() if as_color(places[0][1])}
    out = [f"{len(names)} files read. Numbers say how often a value is used."]
    if painted:
        homes = Counter(places[0][2] for places in painted.values())
        out.append(f"Color tokens ({len(painted)}, mostly in {homes.most_common(1)[0][0]}):")
        for name, places in list(painted.items())[:30]:
            dark = next((v for where, v, _, _ in places if where == "dark"), "")
            out.append(f"  {name}: {places[0][1]}" + (f"  dark: {dark}" if dark else ""))
        if len(painted) > 30:
            out.append(f"  ... and {len(painted) - 30} more")
    elif any(v.startswith("--") for v in named):
        out.append("Color tokens: used, but defined outside the stylesheets read here, for example in a theme object or a shared package. Find that file first.")
    else:
        out.append("Color tokens: none in this folder. Look for a shared package or a Tailwind configuration; if there is none, put the colors in use into custom properties before you add a page.")
    out.append("Colors used by name: " + listed(named, 20))
    if raw:
        out.append("Colors written as values: " + listed(raw))
    out.append("Type sizes: " + listed(by_kind["size"]))
    fonts = Counter(by_kind["font"])
    for text in texts:
        for match in re.finditer(r"import\s*\{([^}]*)\}\s*from\s*[\"']next/font/google[\"']|family=([\w+]+)|@fontsource(?:-variable)?/([\w-]+)", text):
            for font in (match.group(1) or match.group(2) or match.group(3)).split(","):
                fonts[font.strip().replace("_", " ").replace("+", " ")] += 1
    out.append("Fonts: " + (", ".join(f for f, _ in fonts.most_common(8)) or "none named, so the browser's or the framework's default"))
    out += ["Spacing steps: " + listed(by_kind["space"]), "Corners: " + listed(by_kind["corner"]), "Shadows: " + listed(by_kind["shadow"], 8)]
    parts = sorted({Path(n).stem for n in names if re.search(r"(?:^|/)(?:components?/(?:ui|common|base|shared)|ui)/[\w.-]+\.(?:tsx|jsx|vue|svelte)$", n)})
    out.append(f"Shared components ({len(parts)}): " + (", ".join(parts[:40]) + (" ..." if len(parts) > 40 else "") if parts else "no folder such as components/ui"))
    return out


def judge(uses, tokens, added, report, sources):
    """What the added lines bring in that the project did not have."""
    new = lambda u: u.line in added.get(u.path, {})
    before = {kind: Counter(u.value for u in uses if u.kind == kind and not new(u)) for kind in ("color", "size", "space", "corner", "shadow", "font")}
    top = lambda path: path.split("/")[0]
    named = {(top(u.path), u.value) for u in uses if u.kind == "color"}
    by_value = {}  # {top folder: {color: token}}; the theme of a docs site next door is no help to the app
    for name, places in tokens.items():
        value = as_color(places[0][1])
        if value and places[0][0] == "":
            for folder in {top(u.path) for u in uses}:
                if folder in {top(p[2]) for p in places} or named & {(folder, v) for v in (name, name[2:], name.removeprefix("--color-"))}:
                    by_value.setdefault(folder, {}).setdefault(value, name)
    for name, places in tokens.items():  # --font-sans: Inter, sans-serif
        for _, value, path, line in places if "font" in name else ():
            if line not in added.get(path, {}):
                before["font"].update(re.findall(r"[^,\"']*[^,\"'\s]", value)[:1])
    enough = {"size": 10, "space": 10, "corner": 10, "shadow": 10, "font": 1}  # a project names its fonts once or twice
    told = set()
    for use in uses:
        if not new(use) or (use.kind, use.value) in told:
            continue
        known, lines = before[use.kind], sources.get(use.path, [])
        if use.kind == "color" and re.match(r"#|(?:rgb|hsl|oklch|oklab|hwb)a?\(", use.value):
            here = by_value.get(top(use.path), {})
            token = here.get(as_color(use.value) or "")
            if token:
                told.add((use.kind, use.value))
                report.add("MEDIUM", "raw-color", use.path, use.line, f"{use.value} is the value of {token}. Use the token, or this place keeps the old color when the theme or dark mode changes.", "", lines)
            elif here and use.value not in known:
                told.add((use.kind, use.value))
                report.add("LOW", "raw-color", use.path, use.line, f"{use.value} is no token of this project. Use the nearest token, or add one with a name and a dark value.", "", lines)
            continue
        if use.kind in enough and sum(known.values()) >= enough[use.kind] and use.value not in known and not (use.kind == "font" and GENERIC.match(use.value)):
            told.add((use.kind, use.value))
            what = {"size": "type size", "space": "spacing step", "corner": "corner", "shadow": "shadow", "font": "font"}[use.kind]
            usual = ", ".join(v for v, _ in known.most_common(5))
            report.add("LOW", f"new-{use.kind}", use.path, use.line, f"{use.value} is a new {what} here; so far the project uses {usual}. Keep it only if the design needs one more.", "", lines)


def main():
    parser = argparse.ArgumentParser(description="Lists the colors, type sizes, spacing, corners, and components a project uses, or what a branch adds to them.")
    parser.add_argument("folder", nargs="?", default=".", help="folder of the front end (default: here)")
    parser.add_argument("--base", metavar="REF", help="report only values that this branch adds and the project did not have")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report, root = apei_report.Report("design-inventory"), Path(args.folder)
    if not root.is_dir():
        report.skip(args.folder, "no such folder")
        return report.finish(args)
    added = apei_report.added_lines(root, args.base) if args.base else None
    if args.base and added is None:
        report.skip(args.folder, f"git cannot compare with {args.base}")
        return report.finish(args)
    uses, sheets, sources, texts = [], [], {}, []
    for name in apei_report.walk(root, args.exclude):
        suffix = Path(name).suffix.lower()
        if suffix not in SHEETS | MARKUP or SKIP.search(name):
            continue
        text = apei_report.read_text(root / name, 1_000_000)
        if text is None:
            continue
        found = list(read_uses(text, name))
        if suffix in SHEETS:
            sheets.append((name, text))
        if found or suffix in SHEETS:
            uses += found
            sources[name] = text.splitlines()
        if "font" in text:
            texts.append(text)
    if not sources and not args.base:
        report.skip(args.folder, "no stylesheet or component with classes")
        return report.finish(args)
    tokens = tokens_of(sheets)
    is_color = lambda value: re.match(r"--|#|\w+\(", value) or ROLE.match(value) or f"--{value}" in tokens or f"--color-{value}" in tokens
    uses = [u for u in uses if u.kind != "color" or is_color(u.value)]
    if args.base:
        report.checked = sum(name in added for name in sources)
        judge(uses, tokens, added, report, sources)
        return report.finish(args)
    report.checked = len(sources)
    overview = inventory(uses, tokens, sorted(sources), texts)
    if args.format == "json":
        print(apei_report.json_text({"tool": "design-inventory", "files": len(sources), "overview": overview}))
    else:
        apei_report.say("\n".join(overview))
    return 0


if __name__ == "__main__":
    apei_report.run(main)
