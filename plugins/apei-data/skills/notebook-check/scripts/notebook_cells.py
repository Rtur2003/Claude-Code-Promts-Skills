"""Reads the cells of notebooks: .ipynb (nbformat 3 and 4), Databricks source files, and Jupytext .py files.

Edit shared/notebook_cells.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer. Nothing is executed.
"""

import ast
import json
import re
from json.decoder import scanstring

PYTHON_CELL_MAGICS = {"time", "timeit", "capture", "prun", "px", "local", "spark", "pyspark", "python", "python3", "memit", "mprun", "lprun", "heat", "snakeviz", "pyinstrument", "scalene", "wandb",
                      "skip", "debug", "notify", "chime", "blackcellmagic", "black", "ipytest", "manim"}
UNKNOWN_NAMES = {"run", "pylab", "load", "loadpy", "store", "macro", "autocall", "edit", "recall", "rerun", "include", "importnb", "restart_python"}
SHELL_WORDS = re.compile(r"(?:pip3?|conda|mamba|uv|cd|ls|pwd|mkdir|cat|cp|mv|rm|echo|matplotlib|load_ext|run|time|timeit|env|who|whos|git|wget|curl)[ \t]+[^\s=(.\[:,]|(?:ls|pwd|who|whos)[ \t]*$")
AUTOMAGIC = re.compile(r"[ \t]*(?:(?:ls|ll|pwd|who|whos|env)[ \t]*|(?:ls|ll)[ \t]+-\w+[ \t]*)$")  # these also parse as Python
_WHITE = re.compile(r"[ \t\r\n]*")


class NotebookError(ValueError):
    pass


class Cell:
    def __init__(self, number, kind, source, line, end):
        self.number, self.kind, self.source, self.line, self.end = number, kind, source, line, end
        self.count, self.outputs, self.tags, self.id, self.language = None, [], (), None, None
        self.steps = 1  # how many lines of the file one line of source takes: 1, or 0 when the source is one long JSON string

    def at(self, line):
        """The line in the file for a line of the source, counted from 1."""
        return self.line + (line - 1) * self.steps


class Notebook:
    def __init__(self, cells, metadata, version, language):
        self.cells, self.metadata, self.version, self.language = cells, metadata, version, language
        self.has_outputs = True

    def code(self):
        return [c for c in self.cells if c.kind == "code"]


# ---------------------------------------------------------------- JSON with line numbers

def _skip(text, at):
    return _WHITE.match(text, at).end()


def _members(text, at):
    """Yields (key, start of the value) for the object at `at`. The caller sends back where the value ends."""
    if text[at:at + 1] != "{":
        raise NotebookError("the file is JSON, but not a notebook")
    at = _skip(text, at + 1)
    while text[at:at + 1] == '"':
        key, at = scanstring(text, at + 1)
        at = _skip(text, at)
        if text[at:at + 1] != ":":
            raise json.JSONDecodeError("expected ':'", text, at)
        at = _skip(text, (yield key, _skip(text, at + 1)))
        if text[at:at + 1] == ",":
            at = _skip(text, at + 1)
    if text[at:at + 1] != "}":
        raise json.JSONDecodeError("expected '}'", text, at)
    yield None, at + 1


def _items(text, at, decode):
    """[(value, start, end)] for the array at `at`, and where it ends."""
    if text[at:at + 1] != "[":
        raise NotebookError("`cells` is not a list")
    result, at = [], _skip(text, at + 1)
    while text[at:at + 1] != "]":
        value, end = decode(text, at)
        result.append((value, at, end))
        at = _skip(text, end)
        if text[at:at + 1] == ",":
            at = _skip(text, at + 1)
        elif text[at:at + 1] != "]":
            raise json.JSONDecodeError("expected ',' or ']'", text, at)
    return result, at + 1


def _object(text, at, special, decode):
    """Decodes the object at `at`; `special` maps a key to a function (text, at) -> (value, end)."""
    result, members = {}, _members(text, at)
    key, at = next(members)
    while key is not None:
        value, end = special.get(key, decode)(text, at)
        result[key] = value
        key, at = members.send(end)
    return result, at


def read_ipynb(text):
    decode = json.JSONDecoder(strict=False).raw_decode
    cells = lambda t, a: _items(t, a, decode)
    worksheets = lambda t, a: _items(t, a, lambda t2, a2: _object(t2, a2, {"cells": cells}, decode))
    try:
        book, end = _object(text, _skip(text, 0), {"cells": cells, "worksheets": worksheets}, decode)
        if _skip(text, end) != len(text):
            raise json.JSONDecodeError("text after the end", text, end)
    except RecursionError:
        raise NotebookError("nested too deeply") from None
    except StopIteration as error:
        raise json.JSONDecodeError("unexpected end", text, len(text) - 1) from error
    raw = book.get("cells")
    if raw is None and isinstance(book.get("worksheets"), list):
        raw = [item for sheet, _, _ in book["worksheets"] for item in sheet.get("cells") or []]
    if raw is None:
        raise NotebookError("the file is JSON, but has no cells")
    metadata = book.get("metadata") if isinstance(book.get("metadata"), dict) else {}
    result, line, last = [], 1, 0
    for number, (item, start, end) in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise NotebookError(f"cell {number} is not an object")
        line += text.count("\n", last, start)
        last = start
        source = item.get("source", item.get("input", ""))
        pieces = source if isinstance(source, list) else [source]
        source = "".join(p for p in pieces if isinstance(p, str))
        first, steps = line, 0
        key = re.compile(r'"(?:source|input)"\s*:\s*(\[\s*)?').search(text, start, end)
        if key:
            first += text.count("\n", start, key.end())
            steps = int(bool(key.group(1)) and "\n" in key.group(1))
        cell = Cell(number, {"code": "code"}.get(item.get("cell_type"), "text"), source, first, line + text.count("\n", start, end))
        cell.steps, cell.start = steps, line
        cell.count = item.get("execution_count", item.get("prompt_number"))
        cell.outputs = [o for o in item.get("outputs") or [] if isinstance(o, dict)]
        inner = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        cell.tags = tuple(t for t in inner.get("tags") or () if isinstance(t, str))
        cell.id, cell.language = item.get("id"), item.get("language")
        vscode = inner.get("vscode")
        if isinstance(vscode, dict) and vscode.get("languageId"):
            cell.language = vscode["languageId"]
        result.append(cell)
    version, language = (book.get("nbformat"), book.get("nbformat_minor")), _language(metadata, result)
    if language != "python":  # VS Code writes "python" into the cells of R notebooks too
        for cell in result:
            cell.language = None if cell.language == "python" else cell.language
    return Notebook(result, metadata, version, language)


def _language(metadata, cells):
    info, spec = metadata.get("language_info"), metadata.get("kernelspec")
    for value in (info.get("name") if isinstance(info, dict) else None, spec.get("language") if isinstance(spec, dict) else None,
                  spec.get("name") if isinstance(spec, dict) else None, *(c.language for c in cells if c.kind == "code")):
        if isinstance(value, str) and value:
            value = value.lower()
            return "python" if re.match(r"i?python|pyspark|conda|sage", value) else value
    return "python"


# ---------------------------------------------------------------- notebooks kept as .py files

DATABRICKS = "# Databricks notebook source"
_PERCENT = re.compile(r"^# ?%%(?!\S)(.*)$", re.M)


def is_script_notebook(text):
    head = text[:4000]
    return head.startswith(DATABRICKS) or bool(re.search(r"^# +jupytext:", head, re.M)) or len(_PERCENT.findall(text)) >= 2


def read_script(text):
    """A Databricks export or a Jupytext/percent file. It holds no outputs and no run order."""
    lines, cells = text.split("\n"), []
    databricks = text.startswith(DATABRICKS)
    marks = [n for n, line in enumerate(lines) if (line.startswith("# COMMAND ----------") if databricks else _PERCENT.match(line))]
    starts = [0, *(m + 1 for m in marks)]
    for number, (start, end) in enumerate(zip(starts, [*marks, len(lines)]), 1):
        body, kind = lines[start:end], "code"
        if databricks:
            magic = [re.sub(r"^# MAGIC ?", "", line) for line in body if line.startswith("# MAGIC")]
            if magic and re.match(r"%(?:md|sql|scala|r|sh|fs|html)\b", magic[0]):
                body, kind = ["%%" + magic[0][1:], *magic[1:]], "text" if magic[0].startswith("%md") else "code"
            elif magic:
                body = [re.sub(r"^# MAGIC ?", "", line) for line in body]
        elif number > 1 and re.search(r"\[(?:markdown|md|raw)\]", lines[start - 1]):
            kind = "text"
        cells.append(Cell(number, kind, "\n".join(body), start + 1, end))
        cells[-1].start = start + 1
    book = Notebook(cells, {}, (None, None), "python")
    book.has_outputs = False
    return book


# ---------------------------------------------------------------- IPython syntax

def _open_at_line_starts(source):
    """For every line: True when it starts inside a string or bracket, or continues the line before."""
    state, quote, depth, at, size = [False], "", 0, 0, len(source)
    while at < size:
        char = source[at]
        if quote:
            if char == "\\":
                if source[at + 1:at + 2] == "\n":
                    state.append(True)
                at += 2
                continue
            if source.startswith(quote, at):
                at += len(quote)
                quote = ""
                continue
            if char == "\n":
                if len(quote) == 1:
                    quote = ""
                state.append(bool(quote) or depth > 0)
        elif char in "\"'":
            quote = source[at:at + 3] if source[at:at + 3] in ('"""', "'''") else char
            at += len(quote)
            continue
        elif char == "#":
            end = source.find("\n", at)
            at = size if end < 0 else end
            continue
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char == "\n":
            state.append(depth > 0 or source[at - 1:at] == "\\")
        at += 1
    return state


class Code:
    """One code cell as Python: `tree` is None when it cannot be parsed."""

    def __init__(self):
        self.tree, self.error, self.shell, self.binds, self.unknown, self.foreign, self.local, self.plain = None, None, [], set(), False, "", False, ""


def python_of(source):
    """Takes the IPython parts out of a cell and parses the rest. Line numbers stay as they were."""
    code = Code()
    lines = source.replace("\r\n", "\n").split("\n")
    first = next((n for n, line in enumerate(lines) if line.strip()), None)
    if first is None:
        code.tree = ast.Module([], [])
        return code
    if indent := re.match(r"[ \t]*", lines[first]).group():  # IPython removes the indentation of the first line everywhere
        lines = [line[len(indent):] if line.startswith(indent) else line for line in lines]
    while first < len(lines) and (match := re.match(r"\s*%%([\w.]+)[ \t]*(.*)$", lines[first])):
        name, rest = match.groups()
        code.shell.append((first + 1, lines[first].strip()))
        if name not in PYTHON_CELL_MAGICS:
            code.foreign = name
            code.binds |= set(re.findall(r"(?<![\w.-])[A-Za-z_]\w*", rest)) | set(re.findall(r"^[ \t]*(?:cp?def|def|class)\s+(?:inline\s+)?(?:[\w\[\]]+\s+)*?(\w+)\s*[(:]", source, re.M))
            code.unknown = name in ("run", "R", "rpush", "rpull", "julia")
            code.tree = ast.Module([], [])
            return code
        code.binds |= set(re.findall(r"(?<![\w.-])[A-Za-z_]\w*", rest)) if name == "capture" else set()
        code.local = code.local or name == "timeit"
        lines[first] = "" if name != "time" or not rest else rest
        first += 1
    opened, index = _open_at_line_starts("\n".join(lines)), 0
    while index < len(lines):
        line = lines[index]
        begin = index
        index += 1
        if opened[begin] if begin < len(opened) else False:
            continue
        match = re.match(r"(\s*)(?:([\w.]+(?:\s*,\s*[\w.]+)*(?:\[[\"']?\w+[\"']?\])?)\s*=\s*)?([%!])(?![=\s]?$)(.*)$", line)
        if match and not (match.group(2) is None and match.group(3) == "%" and re.match(r"[\s(]", match.group(4) or " ")):
            indent, target, mark, rest = match.groups()
            while rest.rstrip().endswith("\\") and index < len(lines):
                rest = rest.rstrip()[:-1] + " " + lines[index].strip()
                lines[index] = ""
                index += 1
            while index < len(lines) and index < len(opened) and opened[index]:  # an open bracket or string goes on
                rest += " " + lines[index].strip()
                lines[index] = ""
                index += 1
            code.shell.append((begin + 1, mark + rest))
            word = re.match(r"\w*", rest).group()
            if mark == "%" and word in UNKNOWN_NAMES:
                code.unknown = True
            if mark == "%" and word in ("memit", "prun"):  # these run their line in the namespace of the notebook
                code.binds |= set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\s*=(?!=)", rest))
            statement = re.match(r"time(?:\s+-\w+)*\s+(.+)$", rest) if mark == "%" and not target else None
            if statement and _parses(statement.group(1)):
                lines[begin] = indent + statement.group(1)
            else:
                lines[begin] = f"{indent}{target} = None" if target else indent + "pass"
        elif AUTOMAGIC.match(line):
            code.shell.append((begin + 1, "%" + line.strip()))
            lines[begin] = re.match(r"\s*", line).group() + "pass"
        elif re.match(r"\s*\?{1,2}[\w.*]+\s*;?$|\s*[\w.*\[\]()'\"%]+\?{1,2}\s*;?$", line):
            lines[begin] = re.match(r"\s*", line).group() + "pass"
    code.plain = "\n".join(lines)
    code.tree, code.error = _parse(code.plain)
    if code.tree is None:  # `pip install x` without a mark works in IPython too
        changed = False
        for number, line in enumerate(lines):
            if SHELL_WORDS.match(line.strip()) and not (number < len(opened) and opened[number]):
                code.shell.append((number + 1, "%" + line.strip()))
                code.unknown = code.unknown or line.strip().startswith("run ")
                lines[number], changed = re.match(r"\s*", line).group() + "pass", True
        if changed:
            code.plain = "\n".join(lines)
            code.tree, code.error = _parse(code.plain)
    return code


def _parses(text):
    return _parse(text)[0] is not None


def _parse(text):
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # "\d" in somebody's string is not our business
            return compile(text, "cell", "exec", ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT, dont_inherit=True), None
    except SyntaxError as error:
        return None, error
    except (ValueError, RecursionError, MemoryError) as error:
        return None, SyntaxError(str(error))
