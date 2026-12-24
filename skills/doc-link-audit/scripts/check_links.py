#!/usr/bin/env python3
"""Finds links in Markdown that lead nowhere: missing files, missing headings, and pages that nothing links to.

    check_links.py                       every .md, .mdx, and .markdown file under the current directory
    check_links.py docs                  one folder, or one file
    check_links.py --orphans             also list the pages that no other page links to

No network: request_links.py next to this script asks the external links.

It reads Markdown line by line the way GitHub does: fences, indented code, comments, escapes, link titles,
angle brackets, parentheses in a target, reference definitions, and href, src, id, and name in HTML.
Exit code: 0 = no broken link, 1 = a broken link (with --strict also an orphan page), 2 = nothing, or not
everything, could be checked. Standard library only.
"""

import argparse
import bisect
import difflib
import html
import os
import re
import sys
import unicodedata
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apei_report  # noqa: E402

PAGES = (".md", ".mdx", ".markdown")
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", ".git"}

LIST_ITEM = re.compile(r"([-*+]|\d{1,9}[.)])(?:([ \t]+)|$)")
FENCE = re.compile(r"(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
CONTRIBUTORS = re.compile(r'<a href="#[a-z]+-[\w-]+" title="[\w ,]+">')  # icons of the all-contributors bot, which point nowhere by design
RAW_HTML = re.compile(r"<(pre|script|style|textarea)\b[^>]*>", re.I)
CODE_SPAN = re.compile(r"(?<![`\\])(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)
DEFINITION = re.compile(r"^[ ]{0,3}\[((?:\\.|[^\[\]\\])+)\]:[ \t]*(<[^<>\n]*>|\S+)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?[ \t]*$", re.M)
HTML_TAG = re.compile(r"</?[A-Za-z][\w:.-]*(?:\s+(?:[^<>\"'{}]|\"[^\"]*\"|'[^']*'|\{[^{}]*\})*)?/?>")
HTML_LINK = re.compile(r"^<(a|img|source|video|audio|iframe)\b", re.I)
HTML_TARGET = re.compile(r"""\s(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
HTML_ID = re.compile(r"""\s(?:id|name)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>{}=]+))""", re.I)
HTML_HEADING = re.compile(r"<h([1-6])\b[^>]*>([^<]{0,300}(?:<(?!/?h[1-6]\b)[^<]{0,300}){0,10})</h\1\s*>", re.I)
AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*)>")
SPECIAL = re.compile(r"[\\<\[\]]")
LABEL = re.compile(r"\[[^\[\]\n]*\]")
SPACED = re.compile(r"\(([^()\n\"'<>`]{1,300})\)")
TITLE = re.compile(r"\s+(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\))")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")
TEMPLATE = re.compile(r"[{}<>]|^\$|\$\(|\.\.\.|^[~@]/|::|^(crate|self|super)(#|$)")
# In this order: placeholders, ~/ and @/ which a bundler replaces, and Rust items that rustdoc resolves
PLACEHOLDER = re.compile(r"\W*(url|uri|link|href|path|target|address|website|source|image[-_ ]?url|[a-z]+[-_](url|link)|xxx+|todo|tbd)\W*", re.I)
ONE_COMPUTER = re.compile(r"/(Users|home|tmp|var|workspace|private|mnt|root|opt)/|[A-Za-z]:[\\/]")

# ../../issues in a README opens the issue page of the repository on GitHub.
FORGE_PAGE = re.compile(r"(\.\./)+(issues|pulls?|discussions|wiki|releases|actions|security|projects|stargazers|commits?|compare|graphs|milestones?"
                        r"|labels|packages|settings|deployments|network|branches|tags|blob|tree|raw|edit|new|merge_requests|-/)(/|$|\?)")
SITE_CONFIG = re.compile(r"(^|/)(mkdocs\.ya?ml|zensical\.toml|docusaurus\.config\.\w+|_config\.ya?ml|book\.toml|conf\.py|hugo\.(toml|ya?ml|json)|astro\.config\.\w+"
                         r"|\.vitepress/config\.\w+|\.vuepress/config\.\w+|mint\.json|docs\.json|_sidebar\.md|\.gitbook\.ya?ml|docfx\.json|antora\.yml"
                         r"|content/_index\.md|gatsby-config\.\w+|eleventy\.config\.\w+|\.eleventy\.js|rspress\.config\.\w+)$")
APP_CONFIG = re.compile(r"(svelte|next|nuxt|gatsby|remix|vite|velite|source|contentlayer)\.config\.\w+|gatsby-config\.\w+|_quarto\.yml$")
FORGE_FILES = re.compile(r"[^/]*$|(.*/)?\.github/")  # pages that people read on GitHub even when the project has a site
STATIC_FOLDERS = ("", "static", "public", "docs", "src", "content", "src/pages", "src/content/docs", "docs/public", "website/static", "docs/static", "source")
ENTRY_PAGES = re.compile(r"^(README|INDEX|CHANGELOG|CHANGES|CONTRIBUTING|LICEN[SC]E|CLAUDE|AGENTS?|GEMINI|SKILL|MEMORY|QUICK-?START|USAGE|REPOSITORY-MAP|SECURITY"
                         r"|CODE_OF_CONDUCT|SUPPORT|GOVERNANCE|MAINTAINERS|AUTHORS|HISTORY|RELEASES?|RELEASE[-_]NOTES|NOTICE|NEWS|TODO|ROADMAP|SUMMARY|_\w*)\b", re.I)


# --- Blocks: what is prose, and where the headings are ----------------------------

def blank(text):
    return re.sub(r"[^\n]", " ", text) if "\n" in text else " " * len(text)


class Page:
    """One Markdown file: `prose` is the text with all code and comments blanked out, at the same offsets."""

    def __init__(self, text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.text = text
        self.lines = text.split("\n")
        self.headings, self.breaks = [], set()
        self.prose = CONTRIBUTORS.sub(lambda m: blank(m.group(0)), self.blocks())
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.chunks = self.split()
        prose = list(self.prose)
        for start, end in self.chunks:
            for match in CODE_SPAN.finditer(self.prose, start, end):
                prose[match.start():match.end()] = blank(match.group(0))
        self.prose = "".join(prose)

    def line_at(self, offset):
        return bisect.bisect_right(self.starts, offset)

    def blocks(self):
        out = []
        fence = raw = None               # an open fence: (character, length, quote depth, list indent, own indent)
        comment = code = False
        after_blank, paragraph, lists = True, [], []
        front = re.match(r"---[ \t]*\n[\s\S]*?\n(---|\.\.\.)[ \t]*(?=\n|$)", self.text)
        skip_to = front.group(0).count("\n") + 1 if front else 0
        self.front_matter = front.group(0) if front else ""
        for number, line in enumerate(self.lines):
            if number < skip_to:
                out.append(blank(line))
                continue
            shown = line
            if comment:
                end = line.find("-->")
                if end < 0:
                    out.append(blank(line))
                    continue
                shown, comment = " " * (end + 3) + line[end + 3:], False
            quote = re.match(r"(?:[ ]{0,3}>[ ]?)+", shown)
            depth = quote.group(0).count(">") if quote else 0
            body = shown[quote.end():] if quote else shown
            flat = body.expandtabs(4)
            indent = len(flat) - len(flat.lstrip(" "))
            content = flat.strip()
            if raw:
                end = re.search(rf"</{raw}\s*>", line, re.I)
                out.append(blank(line) if not end else " " * end.end() + line[end.end():])
                raw = None if end else raw
                continue
            if fence:
                character, length, fence_depth, fence_indent, own = fence
                if depth >= fence_depth and (not content or indent >= fence_indent):
                    if re.fullmatch(re.escape(character) + "{%d,}" % length, content) and indent < max(fence_indent, own) + 4:
                        fence, after_blank = None, True
                    out.append(blank(line))
                    self.breaks.add(number)
                    continue
                fence = None  # the list item or the quotation that held the fence is over
            if not content:
                out.append(blank(line))
                self.breaks.add(number)
                after_blank, paragraph = True, []
                continue
            marker = LIST_ITEM.match(content)
            starts_block = bool(marker or FENCE.match(content) or HEADING.match(content))
            while lists and indent < lists[-1] and (after_blank or starts_block):
                lists.pop()
            base = lists[-1] if lists else 0
            if indent >= base + 4 and (after_blank or code):
                out.append(blank(line))
                self.breaks.add(number)
                code, after_blank = True, False
                continue
            code = False
            position = indent
            while marker and not re.fullmatch(r"([-*_])(?:[ \t]*\1){2,}", content):
                space = len(marker.group(2) or " ")
                while lists and position < lists[-1]:
                    lists.pop()
                position += len(marker.group(1)) + (space if space <= 4 else 1)
                lists.append(position)
                self.breaks.add(number)
                content, paragraph = content[marker.end():], []
                marker = LIST_ITEM.match(content)
            opening = FENCE.match(content)
            if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
                fence = (opening.group(1)[0], len(opening.group(1)), depth, lists[-1] if lists and indent >= lists[-1] - (position - indent) else 0, indent)
                out.append(blank(line))
                self.breaks.add(number)
                paragraph = []
                continue
            visible = CODE_SPAN.sub(lambda m: blank(m.group(0)), shown)
            while (start := visible.find("<!--")) >= 0:
                end = visible.find("-->", start)
                stop = len(visible) if end < 0 else end + 3
                visible = visible[:start] + " " * (stop - start) + visible[stop:]
                shown = shown[:start] + " " * (stop - start) + shown[stop:]
                comment = end < 0
            opened = RAW_HTML.search(visible) if RAW_HTML.match(content) else None  # only at the start of a line
            if opened and not re.search(rf"</{opened.group(1)}\s*>", visible[opened.end():], re.I):
                raw = opened.group(1)
                shown = shown[:opened.end()] + blank(shown[opened.end():])
            elif opened:
                shown = re.sub(r"(<(pre|script|style|textarea)\b[^>]*>)(.*?)(</\2\s*>)", lambda m: m.group(1) + blank(m.group(3)) + m.group(4), shown, flags=re.I)
            heading = HEADING.match(content)
            underline = re.fullmatch(r"(=+|-+)[ \t]*", content)
            if heading:
                self.headings.append((number + 1, heading.group(2) or ""))
                self.breaks.update((number, number + 1))
                paragraph = []
            elif underline and paragraph and indent < base + 4:
                self.headings.append((number, " ".join(paragraph)))
                self.breaks.add(number + 1)
                paragraph = []
            elif not re.fullmatch(r"([-*_])(?:[ \t]*\1){2,}", content):
                paragraph = [*paragraph, content][-20:]
            if content.startswith("|") or after_blank:
                self.breaks.add(number)
            after_blank = False
            out.append(shown)
        return "\n".join(out)

    def split(self):
        """Offsets of the blocks. A code span or a link never reaches from one block into the next."""
        chunks, start = [], 0
        for number in range(len(self.lines) + 1):
            if number == len(self.lines) or number in self.breaks:
                end = self.starts[number] if number < len(self.lines) else len(self.prose)
                if end > start and self.prose[start:end].strip():
                    chunks.append((start, end))
                start = end
        return chunks

    # --- Inline: links, references, and anchors

    def links(self):
        """(offset, target, kind) for each link and image; kind is "link", "space", or "autolink"."""
        for start, end in self.chunks:
            yield from self.inline(start, end)
        for match in HTML_TAG.finditer(self.prose):
            if HTML_LINK.match(match.group(0)):
                for target in HTML_TARGET.finditer(match.group(0)):
                    yield match.start() + target.start(), html.unescape(target.group(1) if target.group(1) is not None else target.group(2)), "link"
        for match in DEFINITION.finditer(self.prose):
            target = match.group(2)
            if not match.group(1).startswith("^") and (target.startswith("<") or re.search(r"[/.#]", target)):
                yield match.start(), clean(target.strip("<>")), "link"

    def inline(self, position, end):
        text, stack = self.prose, []
        while found := SPECIAL.search(text, position, end):
            position, character = found.start(), found.group(0)
            if character == "\\":
                position += 2
                continue
            if character == "<":
                match = AUTOLINK.match(text, position, end)
                if match:
                    yield position, match.group(1), "autolink"
                match = match or HTML_TAG.match(text, position, end)
                position = match.end() if match else position + 1
                continue
            if character == "[":
                stack.append(position)
            elif stack:
                opened = stack.pop()
                following = text[position + 1:position + 2] if position + 1 < end else ""
                if following == "[":  # [text][label]: what comes after the label belongs to neither
                    second = LABEL.match(text, position + 1, end)
                    position = second.end() if second else position + 1
                    continue
                if following == "(":
                    target, stop = destination(text, position + 2, end)
                    if target is not None and (target or not self.text[position + 2:stop - 1].strip()):
                        yield opened, target, "link"
                        position = stop
                        continue
                    spaced = SPACED.match(text, position + 1, end)
                    if spaced and " " in spaced.group(1).strip():
                        yield opened, spaced.group(1).strip(), "space"
            position += 1

    def anchors(self):
        """Every name that a #fragment can reach, as GitHub builds them."""
        if not hasattr(self, "names"):
            names, seen = set(), {}
            found = [(self.line_at(m.start()), " ".join(m.group(2).split())) for m in HTML_HEADING.finditer(self.prose)]  # they get an anchor too
            for _, text in sorted([*self.headings, *found], key=lambda heading: heading[0]):
                explicit = re.search(r"\{\s*#([^\s}]+)[^}]*\}\s*$", text)
                if explicit:
                    names.add(explicit.group(1))
                    text = text[:explicit.start()]
                elif listed := re.search(r"\{:?\s*[.\w][^{}]*\}\s*$", text):  # an attribute list, which only site generators hide
                    names.add(slugify(plain(text[:listed.start()]).replace("\u200b", "").strip()))
                slug = slugify(plain(text))
                unique = slug
                while unique in seen:
                    seen[slug] += 1
                    unique = f"{slug}-{seen[slug]}"
                seen[unique] = 0
                names.add(unique)
            for match in HTML_TAG.finditer(self.prose):
                names |= {html.unescape(next(filter(None, found.groups()), "")) for found in HTML_ID.finditer(match.group(0))}
            names |= set(re.findall(r"\{:?\s*#([\w-]+)[^}]*\}", self.prose))  # attribute lists
            names |= {"fn" + name for name in re.findall(r"^\[\^([^\]]+)\]:", self.prose, re.M)}
            self.names = names
        return self.names


def destination(text, position, end):
    """The target of `](...)` and the offset behind it, or (None, 0) when this is not a link."""
    while position < end and text[position] in " \t\n":
        position += 1
    if position < end and text[position] == "<":
        match = re.compile(r"<((?:\\.|[^<>\n\\])*)>").match(text, position, end)
        if not match:
            return None, 0
        target, position = match.group(1), match.end()
    else:
        start, depth = position, 0
        while position < end:
            character = text[position]
            if character == "\\" and position + 1 < end and text[position + 1] in "()\\_*[]#!<>&~`'\"":
                position += 2
                continue
            if character in " \t\n":
                break
            depth += (character == "(") - (character == ")")
            if depth < 0:
                break
            if depth > 32:  # GitHub's parser stops there as well
                return None, 0
            position += 1
        if depth > 0:
            return None, 0
        target = text[start:position]
    title = TITLE.match(text, position, end)
    position = title.end() if title else position
    while position < end and text[position] in " \t\n":
        position += 1
    return (clean(target), position + 1) if position < end and text[position] == ")" else (None, 0)


def clean(target):
    return html.unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", target)).strip()


def plain(heading):
    """The text of a heading without its markup. Code is set aside first, because markup inside it is text."""
    codes = []

    def keep(match):
        codes.append(match.group(2).strip())
        return f"\0{len(codes) - 1}\0"

    text = markup(CODE_SPAN.sub(keep, heading[:1000].replace("\0", "")))
    return re.sub("\0(\\d+)\0", lambda m: codes[int(m.group(1))], text)


def markup(text):
    text = re.sub(r"<!--.*?-->", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|!\[[^\]]*\]\[[^\]]*\]", "", text)
    for _ in range(3):
        text = re.sub(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\](?:\((?:[^()]|\([^()]*\))*\)|\[[^\]]*\])", r"\1", text)
    text = HTML_TAG.sub("", AUTOLINK.sub(r"\1", text))
    text = re.sub(r"(?<![\w\\])(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    text = re.sub(r"(?<!\\)\*|~~", "", text)
    return html.unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text))


def slugify(text):
    """GitHub's rule: lower case, drop everything but letters, marks, digits, _ and -, and turn each space into one hyphen."""
    kept = []
    for character in text.strip().lower():
        kind = unicodedata.category(character)
        if character in " \t":
            kept.append("-")
        elif character in "-_" or kind[0] in "LMN" and kind != "No" or kind == "Pc":
            kept.append(character)
    return "".join(kept)


def loose(name):
    """What is left when only letters and digits count. Site generators differ in all the rest."""
    text = unicodedata.normalize("NFKD", urllib.parse.unquote(name)).lower()
    return "".join(c for c in text if c.isalnum())


# --- Files ---------------------------------------------------------------------------

class Tree:
    """Looks paths up with exact upper and lower case on every operating system."""

    def __init__(self):
        self.cache, self.folded = {}, {}

    def names(self, folder):
        if folder not in self.cache:
            try:
                self.cache[folder] = {unicodedata.normalize("NFC", name): name for name in os.listdir(folder)}
            except OSError:
                self.cache[folder] = {}
        return self.cache[folder]

    def lower(self, folder):
        if folder not in self.folded:
            self.folded[folder] = {name.lower(): name for name in self.names(folder)}
        return self.folded[folder]

    def find(self, path, top, exact=False):
        """(real path or None, a path that differs only in case or None)"""
        path = os.path.normpath(path)
        if path == top:
            return path, None
        relative = os.path.relpath(path, top)
        if relative.startswith(".."):
            return (path, None) if os.path.exists(path) else (None, None)
        current, other = top, False
        for part in relative.split(os.sep):
            known, wanted = self.names(current), unicodedata.normalize("NFC", part)
            if wanted not in known:
                wanted, other = None if exact else self.lower(current).get(wanted.lower()), True
                if wanted is None:
                    return None, None
            current = os.path.join(current, known[wanted])
        return (None, current) if other else (current, None)


class Audit:
    def __init__(self, root, exclude, report):
        self.report, self.tree, self.pages = report, Tree(), {}
        self.single = root if os.path.isfile(root) else None
        self.root = os.path.realpath(os.path.dirname(root) or "." if self.single else root)
        top = apei_report.git(self.root, "rev-parse", "--show-toplevel")
        self.top = os.path.realpath(top.strip()) if top else self.root
        names = apei_report.walk(self.root, exclude)
        self.site = next((name for name in apei_report.walk(self.top) if SITE_CONFIG.search("/" + name) and not SKIP_DIRS.intersection(name.split("/"))), None)
        if not self.site and "ex_doc" in (apei_report.read_text(os.path.join(self.top, "mix.exs")) or ""):
            self.site = "mix.exs"
        if self.single:
            names = [os.path.basename(root)]
        names = [n for n in names if n.lower().endswith(PAGES) and not SKIP_DIRS.intersection(n.split("/")[:-1]) and ".claude/worktrees/" not in n]
        self.files = names
        self.linked, self.external, self.routes, self.resolved = set(), {}, 0, {}
        self.places, self.apps = {}, {}
        self.flat = self.site == "mix.exs"
        for name in names:
            self.places.setdefault(name.rsplit("/", 1)[-1], []).append(name)

    def page(self, path):
        if path not in self.pages:
            text = apei_report.read_text(path)
            self.pages[path] = Page(text) if text is not None else None
        return self.pages[path]

    def run(self):
        for name in self.files:
            path = os.path.join(self.root, *name.split("/"))
            real = os.path.realpath(path)
            if os.path.islink(path) and real.startswith(self.top + os.sep):
                continue  # GitHub shows the file that the link points to, and that one is checked in its own place
            page = self.page(path)
            if page is None:
                self.report.skip(name, "binary, too large, or unreadable")
                continue
            self.report.checked += 1
            for offset, target, kind in page.links():
                self.check(name, path, page, page.line_at(offset), target, kind)
            self.references(name, page)

    def add(self, severity, rule, name, page, line, message):
        self.report.add(severity, rule, name, line, message, page.lines[line - 1].strip() if line else "", page.lines)

    def check(self, name, path, page, line, target, kind):
        if not target:
            self.add("LOW", "empty-link", name, page, line, "the link has no target")
        if not target or TEMPLATE.search(target) or PLACEHOLDER.fullmatch(target):
            return
        if target.startswith("//") or SCHEME.match(target):
            if re.match(r"(https?:)?//", target, re.I) and kind != "space":
                self.external.setdefault(target if ":" in target.split("/")[0] else "https:" + target, []).append((name, line, page))
            return
        if kind == "autolink":
            return
        address, _, fragment = target.partition("#")
        address = urllib.parse.unquote(address.split("?")[0])
        fragment = urllib.parse.unquote(fragment)
        site = self.on_a_site(path)
        if kind == "space":
            if address and self.tree.find(self.place(path, address), self.top)[0]:
                self.add("HIGH", "space-in-target", name, page, line, f"a space ends the target, so this is not a link. Write %20 for each space, or <{target}>")
            return
        if not address:
            self.anchor(name, page, line, path, fragment, "this page", site)
            return
        if FORGE_PAGE.match(address) and (".github/" in self.from_top(path) or self.from_top(self.place(path, address)).startswith("..")):
            return
        found, other_case = self.resolve(path, address, site)
        if found is None and other_case:
            shown = self.from_top(other_case)
            self.add("HIGH", "wrong-case", name, page, line, f"{address} exists only as {shown}. The link works on macOS and Windows, and fails on GitHub and Linux")
            found = other_case
        if found is None:
            if site and not address.lower().endswith(PAGES) and (address.startswith("/") or not re.search(r"\.(png|jpe?g|gif|svg|webp|avif|pdf)$", address, re.I)):
                self.routes += 1
                return
            by_url = None if site or address.lower().endswith(PAGES) else self.resolve(path, address, True)[0]
            if by_url and address.endswith(("/", ".html")) and not os.path.isdir(by_url):
                self.linked.add(os.path.realpath(by_url))
                self.add("MEDIUM", "site-link", name, page, line, f"{address} is the address of {self.from_top(by_url)} on a website built from these files. On GitHub it leads nowhere; link to the .md file")
            elif ONE_COMPUTER.match(address):
                self.add("HIGH", "broken-link", name, page, line, f"{address} is a path on one computer. Link to the file relative to this page")
            elif address.startswith("/") and not address.lower().endswith(PAGES):
                self.add("MEDIUM", "root-relative-link", name, page, line, f"GitHub looks for {address} from the top of the repository, where it does not exist. It can only work on a website")
            else:
                self.add("HIGH", "broken-link", name, page, line, f"{address} does not exist{self.hint(path, address)}")
            return
        if os.path.isdir(found):
            inside = [n for n in self.tree.names(found) if re.match(r"(readme|index|_index)\.(md|mdx|markdown)$", n, re.I)]
            found = os.path.join(found, sorted(inside)[-1]) if inside else found
        self.linked.add(os.path.realpath(found))
        if fragment and found.lower().endswith(PAGES):
            if site and not address.lower().endswith(PAGES) and not self.reaches(found, fragment):
                self.routes += 1  # one address can mean two pages, depending on the generator
            else:
                self.anchor(name, page, line, found, fragment, self.from_top(found), site)

    def on_a_site(self, path):
        """True for pages that a website shows: a documentation generator exists, or the page is inside a web app."""
        shown = self.from_top(path)
        if path.endswith(".mdx") or FORGE_FILES.match(shown):
            return path.endswith(".mdx")
        folder = os.path.dirname(path)
        while folder != self.top and folder.startswith(self.top):
            if folder not in self.apps:
                self.apps[folder] = any(APP_CONFIG.match(name) for name in self.tree.names(folder))
            if self.apps[folder]:
                return True
            folder = os.path.dirname(folder)
        return bool(self.site)

    def from_top(self, path):
        return os.path.relpath(path, self.top).replace(os.sep, "/")

    def place(self, path, address):
        return os.path.join(self.top, address.lstrip("/")) if address.startswith("/") else os.path.join(os.path.dirname(path), address)

    def resolve(self, path, address, site):
        key = (os.path.dirname(path) if not site else path, address, bool(site))
        if key not in self.resolved:
            self.resolved[key] = self.look_up(path, address, site)
        return self.resolved[key]

    def look_up(self, path, address, site):
        found, other = self.tree.find(self.place(path, address), self.top)
        if site and not found and self.flat and address.lower().endswith(PAGES):  # ExDoc puts every guide into one folder
            near = self.places.get(os.path.basename(address), [])
            if len(near) == 1:
                return os.path.join(self.root, *near[0].split("/")), None
        if not site or found and (os.path.isfile(found) or not address.startswith("/")):
            return found, other
        bare = address.lstrip("/")
        folders = [os.path.dirname(path)] if not address.startswith("/") else []
        folder = os.path.dirname(path)
        while folder.startswith(self.top):  # the content folder of the site is one of the parents
            folders += [os.path.join(folder, extra) for extra in STATIC_FOLDERS]
            if folder == self.top:
                break
            folder = os.path.dirname(folder)
        if not address.startswith("/"):  # /guide/page/ is one level deeper than guide/page.md
            folders.insert(1, os.path.splitext(path)[0])
        stem = re.sub(r"(\.html|/)$", "", bare)
        for folder in folders:
            for candidate in (bare, stem + ".md", stem + ".mdx", stem + "/index.md", stem + "/index.mdx", stem + "/README.md", stem + "/_index.md"):
                if candidate.strip("/"):
                    hit, _ = self.tree.find(os.path.join(folder, candidate), self.top, exact=True)
                    if hit:
                        return hit, None
        return found, other

    def hint(self, path, address):
        where = self.place(path, address)
        for ending in (".md", ".mdx"):
            if self.tree.find(where.rstrip("/\\") + ending, self.top)[0]:
                return f". There is a {os.path.basename(where)}{ending}"
        base = os.path.basename(address.rstrip("/"))
        near = self.places.get(base, [])
        if len(near) == 1:
            return f". The file is now at {near[0]}"
        close = difflib.get_close_matches(base, self.tree.names(os.path.normpath(os.path.dirname(where))), 1, 0.8)
        return f". Did you mean {close[0]}?" if close else ""

    def reaches(self, path, fragment):
        page = self.page(path)
        return page is None or loose(fragment) in {loose(name) for name in page.anchors()}

    def anchor(self, name, page, line, path, fragment, shown, site):
        target = self.page(path)
        fragment = re.sub(r"^user-content-", "", fragment)
        if target is None or not fragment or fragment.lower() in ("top", "readme") or re.match(r"L\d+|:~:|/|\?", fragment):
            return
        names = target.anchors()
        same = lambda text: unicodedata.normalize("NFC", text).replace("\ufe0f", "")
        if same(fragment) in {same(n) for n in names}:
            return
        if site and (loose(fragment) in {loose(n) for n in names} or re.search(r"__tabbed|^fn|=", fragment) or path.endswith(".mdx")
                     or re.search(r"^\s*(:::\s*\w|===[+!]*\s+\")", target.text, re.M)):  # pages with generated API entries or tabs
            return
        if fragment.lower() in {n.lower() for n in names}:
            self.add("LOW", "anchor-case", name, page, line, f"#{fragment} differs from the heading's anchor only in upper and lower case; write #{fragment.lower()}")
            return
        folder = os.path.dirname(path)
        if shown == "this page" and len(self.files) < 5000 and not FORGE_FILES.match(self.from_top(path)):
            for other in sorted(name for name in self.tree.names(folder) if not name.lower().startswith("readme")):
                beside = os.path.join(folder, other)
                if other.lower().endswith(PAGES) and beside != path and self.page(beside) and fragment in self.page(beside).anchors():
                    self.add("MEDIUM", "anchor-elsewhere", name, page, line, f"#{fragment} is not on this page but on {other} next to it. It works only if a build joins the two; otherwise link to {other}#{fragment}")
                    return
        close = next((n for n in names if loose(n) == loose(fragment)), None) or next(iter(difflib.get_close_matches(fragment.lower(), names, 1, 0.75)), None)
        self.add("HIGH", "broken-anchor", name, page, line, f"no heading or id gives #{fragment} in {shown}" + (f". Did you mean #{close}?" if close else ""))

    def references(self, name, page):
        """[text][label] without a definition is shown as plain text."""
        defined = {label(match.group(1)) for match in DEFINITION.finditer(page.prose)}
        if not defined:
            return
        for start, end in page.chunks:
            for match in re.finditer(r"(?<![\\\w\]])!?\[(?!\^)([^\[\]\n]+)\]\[([\w][\w .:/&,-]*)\]", page.prose[start:end]):
                wanted = label(match.group(2))
                if wanted not in defined and re.search(r"[A-Za-z]", wanted):
                    self.add("MEDIUM", "undefined-reference", name, page, page.line_at(start + match.start()), f"no line defines [{match.group(2)}], so the text is not a link")

    def orphans(self, listed):
        if self.site:
            self.report.note(f"orphan pages: not judged, because a site generator builds the navigation ({self.site})")
            return
        mentioned, lost = set(), []
        for name in self.files:
            page = self.pages.get(os.path.join(self.root, *name.split("/")))
            if page:
                mentioned |= {(found.rsplit("/", 1)[-1].lower()) for found in re.findall(r"(?<![\w./-])[\w./-]+\.(?:mdx?|markdown)\b", page.text) if not name.endswith("/" + found) and name != found}
        for name in self.files:
            path = os.path.join(self.root, *name.split("/"))
            base = name.rsplit("/", 1)[-1]
            page = self.pages.get(path)
            if page is None or os.path.realpath(path) in self.linked or base.lower() in mentioned or ENTRY_PAGES.match(base):
                continue
            if any(part.startswith(".") or part in ("evals", "plugin-evals", "graders", "fixtures", "testdata") for part in name.split("/")) or re.search(r"^(name|description):", page.front_matter, re.M):
                continue  # templates, commands, agents: a tool finds these by their folder
            lost.append(name)
        for name in lost if listed else []:
            self.report.add("MEDIUM", "orphan-page", name, 0, "no other page that was read links to it or names it")
        if lost and not listed:
            self.report.note(f"{len(lost)} page(s) that no other page links to; --orphans lists them")


def label(text):
    return " ".join(text.split()).casefold()


def main():
    parser = argparse.ArgumentParser(description="Check the links, anchors, and orphan pages of Markdown files.")
    parser.add_argument("root", nargs="?", default=".", help="folder or Markdown file (default: the current directory)")
    parser.add_argument("--check-external", action="store_true", help=argparse.SUPPRESS)  # moved, so that approving this script approves no requests
    parser.add_argument("--exclude", type=apei_report.expression, metavar="REGEX", help="regular expression of paths to skip")
    parser.add_argument("--orphans", action="store_true", help="list the pages that no other page links to (MEDIUM); without it they are only counted")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if not os.path.exists(args.root):
        print(f"error: {args.root} does not exist", file=sys.stderr)
        return 2
    if args.check_external:
        print(f"error: this script does not use the network. Run request_links.py for the external links: {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'request_links.py')}", file=sys.stderr)
        return 2
    report = apei_report.Report("doc-link-audit", "Markdown file")
    audit = Audit(args.root, args.exclude, report)
    audit.run()
    if not audit.single:
        audit.orphans(args.orphans)
    if audit.routes:
        report.note(f"{audit.routes} link(s) to routes of a website were not checked; its generator decides where they lead")
    if audit.external:
        report.note(f"{len(audit.external)} external link(s) not requested; request_links.py asks them")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
