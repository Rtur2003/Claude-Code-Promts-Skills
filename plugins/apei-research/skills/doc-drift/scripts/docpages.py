"""Reads documentation pages as code blocks, inline code, and headings with line numbers. Markdown, MDX, and reStructuredText.

Standard library only.
"""

import re

PAGES = (".md", ".mdx", ".markdown", ".rst")
SHELL = {"sh", "bash", "shell", "console", "zsh", "terminal", "shell-session", "shellsession", "sh-session", "bat", "powershell", "ps1", "cmd", "fish"}


class Code:
    """A code block. `line` is the line of its first row."""
    __slots__ = ("lang", "text", "line", "heading", "lead")

    def __init__(self, lang, text, line, heading, lead):
        self.lang, self.text, self.line, self.heading, self.lead = lang, text, line, heading, lead


class Span:
    """Inline code, with the text line it stands in. `cell` is its column in a table, or -1."""
    __slots__ = ("text", "line", "row", "heading", "cell")

    def __init__(self, text, line, row, heading, cell):
        self.text, self.line, self.row, self.heading, self.cell = text, line, row, heading, cell


class Page:
    def __init__(self, path, text):
        self.path, self.lines = path, text.split("\n")
        self.codes, self.spans, self.prose, self.tables = [], [], [], []
        (self._rst if path.endswith(".rst") else self._markdown)()

    def _markdown(self):
        fence, comment, headings, block, lead, header = None, False, {}, None, "", None
        for number, line in enumerate(self.lines, 1):
            bare = re.sub(r"^\s*(?:>\s?)*", "", line)
            if fence:
                if re.fullmatch(re.escape(fence[0]) + "{%d,}" % len(fence), bare.strip()):
                    block.text = dedent(block.text)
                    fence = None
                else:
                    block.text += line + "\n"
                continue
            match = re.match(r"(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})\s*(.*)$", bare)
            if match and "`" not in match.group(2):
                fence = match.group(1)
                info = match.group(2).strip().lstrip("{.")
                block = Code(re.split(r"[\s{,:}]", info.lower())[0], "", number + 1, trail(headings), (lead + " " + match.group(2)).strip())
                self.codes.append(block)
                continue
            if comment or "<!--" in line:
                before, _, rest = line.partition("<!--") if not comment else ("", "", line)
                comment = "-->" not in rest
                line = before + (rest.partition("-->")[2] if not comment else "")
            match = re.match(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*$", line)
            if match:
                level = len(match.group(1))
                headings = {k: v for k, v in headings.items() if k < level}
                headings[level] = re.sub(r"[`*]", "", match.group(2))
                lead = ""
            if not line.strip():
                header = None
                continue
            row = line.strip()
            if "|" in row and (row.startswith("|") or header):
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", row.strip("|"))]
                if header is None:
                    header = cells
                elif not all(re.fullmatch(r":?-*:?", c) for c in cells):
                    self.tables.append((number, header, cells, trail(headings)))
            else:
                header = None
            lead = row if not match else lead
            self._row(number, line, trail(headings), "`")

    def _rst(self):
        heading, index = "", 0
        while index < len(self.lines):
            line = self.lines[index]
            following = self.lines[index + 1] if index + 1 < len(self.lines) else ""
            if line.strip() and re.fullmatch(r"([=\-~^\"'`#*+.:])\1{2,}", following.strip()) and len(following.strip()) >= len(line.rstrip()) - 1:
                heading = line.strip()
                index += 2
                continue
            match = re.match(r"(\s*)\.\.\s+(?:code-block|code|sourcecode|prompt)::\s*([\w-]*)", line)
            if match or line.rstrip().endswith("::") and not line.lstrip().startswith(".. "):
                indent, lang = len(match.group(1)) if match else len(line) - len(line.lstrip()), match.group(2).lower() if match else ""
                start = index + 1
                while start < len(self.lines) and (not self.lines[start].strip() or re.match(r"\s+:[\w-]+:", self.lines[start])):
                    start += 1
                end = start
                while end < len(self.lines) and (not self.lines[end].strip() or len(self.lines[end]) - len(self.lines[end].lstrip()) > indent):
                    end += 1
                if end > start:
                    self.codes.append(Code(lang, dedent("\n".join(self.lines[start:end])), start + 1, heading, line.strip()))
                if not match:
                    self._row(index + 1, line, heading, "``")
                index = max(end, index + 1)
                continue
            if not line.lstrip().startswith(".. "):
                self._row(index + 1, line, heading, "``")
            index += 1

    def _row(self, number, line, heading, mark):
        self.prose.append((number, line, heading))
        cells = re.split(r"(?<!\\)\|", line.strip().strip("|")) if line.strip().startswith("|") else None
        pattern = r"(?<!`)``([^`]+)``(?!`)" if mark == "``" else r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)"
        for match in re.finditer(pattern, line):
            text = (match.group(1) if mark == "``" else match.group(2)).strip()
            cell = next((i for i, c in enumerate(cells) if match.group() in c), -1) if cells else -1
            self.spans.append(Span(text, number, line, heading, cell))


def trail(headings):
    return " > ".join(headings[k] for k in sorted(headings))


def dedent(text):
    import textwrap
    return textwrap.dedent(text)


def commands(code):
    """[(line, words, text)] for each command of a shell block. Words are split like a shell does; output of the command is left out."""
    prompt = bool(re.search(r"^[ \t]*(?:\$|%|>|PS [^>]*>|C:\\[^>]*>|❯)\s+\S", code.text, re.M))
    found, pending, start = [], "", 0
    for offset, row in enumerate(code.text.split("\n")):
        line = code.line + offset
        if pending:
            row = pending + " " + row.strip()
        else:
            start = line
            if prompt:
                match = re.match(r"\s*(?:\([\w.-]+\)\s*)?(?:\$|%|>|PS [^>]*>|C:\\[^>]*>|❯)\s+(.*)$", row)
                if not match:
                    continue
                row = match.group(1)
        if row.rstrip().endswith(("\\", "`", "^")) and not row.rstrip().endswith("\\\\"):
            pending = row.rstrip()[:-1]
            continue
        pending = ""
        if row.strip().startswith(("#", "//", "::", "REM ")):
            continue
        for piece in split_line(row):
            if piece:
                found.append((start, piece, row.strip()))
    return found


def split_line(row):
    """Commands of one line: splits at && || ; | and drops comments and leading VAR=value words."""
    pieces, words, word, quote, at = [], [], None, "", 0
    while at <= len(row):
        char = row[at] if at < len(row) else "\n"
        if quote:
            if char == quote:
                quote = ""
            elif char == "\n":
                quote = ""
                continue
            else:
                word += char
        elif char in "'\"":
            quote, word = char, word or ""
        elif char == "\\" and at + 1 < len(row):
            at += 1
            word = (word or "") + row[at]
        elif char in " \t\n;|&()" or char == "#" and word is None:
            if word is not None:
                words.append(word)
                word = None
            if char in "\n;|&()#":
                if words:
                    pieces.append(words)
                words = []
                if char == "#":
                    break
        else:
            word = (word or "") + char
        at += 1
    result = []
    for words in pieces:
        while words and (re.match(r"[A-Za-z_]\w*=", words[0]) or words[0] in ("sudo", "time", "env", "exec", "then", "do", "!", "cross-env", "nohup", "command")):
            words = words[1:]
        if words:
            result.append(words)
    return result
