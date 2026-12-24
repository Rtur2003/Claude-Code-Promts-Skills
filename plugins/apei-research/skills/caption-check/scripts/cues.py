"""Reads subtitle files as cues with times in milliseconds: SubRip (.srt), WebVTT (.vtt), YouTube (.sbv), and Advanced SubStation (.ass, .ssa).

What cannot be read is kept as a problem with its line, because a player drops such a cue without a word. Standard library only.
"""

import html
import re

FORMATS = {".srt", ".vtt", ".sbv", ".ass", ".ssa"}
_TIME = r"(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})([.,:])(\d{1,3})(?!\d)"
_ARROW = re.compile(r"\s*" + _TIME + r"\s*(-->|->|–>|—>)\s*" + _TIME + r"(.*)$")
_COMMA = re.compile(r"\s*(\d{1,3}):(\d{1,2}):(\d{1,2})([.])(\d{1,3})\s*(,)\s*(\d{1,3}):(\d{1,2}):(\d{1,2})([.])(\d{1,3})\s*()$")
_LOOKS = re.compile(r"\s*\d{1,3}:\d{1,2}.*?(?:-->|->).*\d")


class CueError(ValueError):
    pass


class Cue:
    __slots__ = ("number", "start", "end", "rows", "line", "extra", "plain", "words")

    def __init__(self, number, start, end, rows, line, extra=""):
        self.number, self.start, self.end, self.line, self.extra = number, start, end, line, extra
        self.rows = [clean(r) for r in rows]
        self.plain = " ".join(filter(None, self.rows))
        self.words = re.findall(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*", self.plain)

    @property
    def spoken(self):
        """The words without [music], (laughs), and lines of a song."""
        text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|^\W*(?:music|applause|laughter|müzik|alkış|musik|musique|música|musica)\W*$", " ", self.plain, flags=re.I)
        return "" if re.search(r"[♪♫#]", text) else " ".join(re.sub(r"^\W*[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ .]+:\s", "", text).split())


class File:
    def __init__(self, kind, lines):
        self.kind, self.lines, self.cues, self.problems = kind, lines, [], []


def clean(row):
    """The text of one line without tags and style commands."""
    row = re.sub(r"\{\\[^}]*\}", "", row)
    return " ".join(html.unescape(re.sub(r"</?(?:[a-zA-Z][^<>]*|\d\d:[\d:.]+)>", "", row)).replace("\u200b", "").split())


def _ms(parts):
    hours, minutes, seconds, mark, rest = parts
    if int(minutes) > 59 or int(seconds) > 59:
        return None
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + (int(rest) * 1000 // 30 if mark == ":" else int(rest.ljust(3, "0")))  # after a colon: frames


def clock(ms):
    sign, ms = "-" if ms < 0 else "", abs(int(ms))
    return f"{sign}{ms // 3600000}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def parse(text, suffix):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kind = suffix.lower().lstrip(".")
    file = File("ass" if kind == "ssa" else kind, lines)
    if file.kind == "ass":
        _ass(file)
    else:
        _blocks(file)
    if not file.cues and not file.problems:
        raise CueError("no subtitle with a time was found")
    return file


def _blocks(file):
    vtt, pattern = file.kind == "vtt", _COMMA if file.kind == "sbv" else _ARROW
    lines, size, at = file.lines, len(file.lines), 0
    if vtt:
        if not re.match(r"WEBVTT(?:[ \t]|$)", lines[0].lstrip("\ufeff")):
            file.problems.append(("HIGH", "no-header", 1, "The file does not begin with WEBVTT, so browsers show none of its subtitles. Put WEBVTT and an empty line at the top."))
        while at < size and lines[at].strip() and "-->" not in lines[at]:
            at += 1
    while at < size:
        if not lines[at].strip():
            at += 1
            continue
        first = at
        if vtt and re.match(r"(?:NOTE|STYLE|REGION)\b", lines[at]) and "-->" not in lines[at]:
            while at < size and lines[at].strip():
                at += 1
            continue
        number = ""
        if not _timing(pattern, lines[at]) and at + 1 < size and _timing(pattern, lines[at + 1]):
            number = lines[at].strip().lstrip("\ufeff")
            at += 1
        if not _timing(pattern, lines[at]):
            while at < size and lines[at].strip():  # words that belong to no cue
                at += 1
            if any(clean(r) for r in lines[first:at]):
                before = f"the subtitle on line {file.cues[-1].line}" if file.cues else "the first subtitle"
                file.problems.append(("MEDIUM", "text-without-time", first + 1, f"These words stand after an empty line behind {before} and have no time of their own. Many players do not show them. Remove the empty line, or give them a time."))
            continue
        line, match = at + 1, pattern.match(lines[at])
        at, rows = at + 1, []
        while at < size and lines[at].strip():
            glued = _timing(pattern, lines[at]) or lines[at].strip().isdigit() and at + 1 < size and _timing(pattern, lines[at + 1])
            if glued:
                file.problems.append(("MEDIUM", "no-empty-line", at + 1, "The empty line between two subtitles is missing. Some players show the number and the time as text."))
                break
            rows.append(lines[at])
            at += 1
        start, end = (_ms(match.groups()[:5]), _ms(match.groups()[6:11])) if match else (None, None)
        if start is None or end is None:
            file.problems.append(("HIGH", "broken-time", line, f"\"{lines[line - 1].strip()[:80]}\" cannot be read as a time, so the subtitle is dropped. Write it like {'00:01:02.500 --> 00:01:05.000' if vtt else '0:01:02.500,0:01:05.000' if file.kind == 'sbv' else '00:01:02,500 --> 00:01:05,000'}."))
            continue
        marks, parts = {match.group(4), match.group(10)}, (match.group(5), match.group(11))
        if vtt and (marks != {"."} or min(map(len, parts)) < 3 or match.group(6) != "-->") or not vtt and (match.group(6) not in ("-->", ",") or ":" in marks):
            file.problems.append(("HIGH", "broken-time", line, f"\"{lines[line - 1].strip()[:80]}\" is not written as the format wants it" + (": WebVTT needs a point and three digits, so browsers drop the subtitle." if vtt else ", so players drop the subtitle or show it at the wrong moment. After the seconds come a comma and milliseconds, not a colon and frames." if ":" in marks else ", so players drop the subtitle.")))
        file.cues.append(Cue(number, start, end, rows, line, match.group(12).strip()))


def _timing(pattern, row):
    return bool(pattern.match(row)) or pattern is _ARROW and bool(_LOOKS.match(row))


def _ass(file):
    order, events = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"], False
    for number, row in enumerate(file.lines, 1):
        if row.strip().startswith("["):
            events = row.strip().lower() == "[events]"
        elif events and row.startswith("Format:"):
            order = [f.strip().lower() for f in row[7:].split(",")]
        elif events and row.startswith("Dialogue:"):
            cells = row[9:].split(",", len(order) - 1)
            fields = dict(zip(order, map(str.strip, cells)))
            times = [re.fullmatch(r"(\d+):(\d\d):(\d\d)([.:])(\d\d)", fields.get(n, "")) for n in ("start", "end")]
            if not all(times):
                file.problems.append(("HIGH", "broken-time", number, "This line has no start and end like 0:01:02.50, so the subtitle is dropped."))
                continue
            text = fields.get("text", "")
            if re.search(r"\\p[1-9]", text):
                continue  # a drawing
            start, end = (_ms(t.groups()) for t in times)
            file.cues.append(Cue("", start, end, re.split(r"\\[Nn]", text), number, fields.get("style", "") + "/" + fields.get("layer", "") + ("/placed" if re.search(r"\\(?:pos|move|an[1-9])", text) else "")))
