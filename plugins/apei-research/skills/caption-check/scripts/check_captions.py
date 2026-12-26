#!/usr/bin/env python3
"""Checks subtitle files, alone or against the original they were translated from.

    check_captions.py talk.srt                            .srt, .vtt, .sbv, .ass, or a folder
    check_captions.py talk.tr.srt --source talk.en.srt    also: is every part translated, at the same time, with the same numbers?
    check_captions.py talk.vtt --length 12:34             also: subtitles after the end of the video

Alone: times that no player can read, ends before starts, wrong order, overlaps, text without a time, damaged letters, numbering, and how many
subtitles are too fast, too long, or too short to read. The limits are those of Netflix for adults (20 characters a second in English, 17 in
Turkish and other translations, 42 in a line, 2 lines, 5/6 to 7 seconds); change them with --cps, --chars, --lines.
Exit code: 0 = nothing HIGH, 1 = HIGH finding, 2 = a file could not be read, or there was no subtitle. No network.
Standard library only.
"""

import argparse
import re
import sys
from bisect import bisect_left
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apei_report  # noqa: E402
import cues  # noqa: E402
import languages  # noqa: E402

HIGH, MEDIUM, LOW = apei_report.SEVERITIES
SHORTEST, LONGEST = 833, 7000  # 5/6 of a second and 7 seconds
MOJIBAKE = re.compile("(?:Ã[\u0080-\u00bf\u0152-\u2122]|Â[\u00a0-\u00bf]|â€[\u0080-\u2122]|Ä[±Ÿ\u0178\u009f°]|Å[Ÿž\u0178\u009f\u017e]|Ð[\u0080-\u00bf]|Ñ[\u0080-\u008f]){1,}|\ufffd")
PLACEHOLDER = re.compile(r"[\[(<]\s*(?:inaudible|unintelligible|indistinct|unclear|anlaşılm\w+|duyulm\w+|unverständlich|inaudible)[^\])>]*[\])>]|\[\s*\?+\s*\]|\?\?\?|(?-i:\bTODO\b(?!\s+[A-Z]{2})|\bFIXME\b)", re.I)
WIDE = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
ADDRESS = re.compile(r"\b(?:https?://|www\.)[^\s<>\"]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|edu|gov|info|dev|ai|co|tv|me)(?:\.[a-z]{2})?\b(?:/[^\s<>\"]*)?|\b[\w.+-]+@[\w-]+\.[\w.]+", re.I)
NUMBER = re.compile(r"\d+(?:[.,:\u00a0\u202f'’ ]\d+)*")
# Miles, feet, inches, pounds, ounces, gallons, acres and their metric partners, both ways.
CONVERSIONS = [f for c in (1.609, 0.3048, 2.54, 0.4536, 28.35, 3.785, 0.4047, 0.9144) for f in (c, 1 / c)]


class Checker:
    def __init__(self, report, args):
        self.report, self.args = report, args

    def load(self, path, name):
        data = path.read_bytes() if path.stat().st_size <= 20_000_000 else None
        if data is None:
            raise cues.CueError("larger than 20 MB")
        self.name, self.path, encoding = name, path, ""
        text = apei_report.read_text(path)
        if text is None:
            raise cues.CueError("binary file, not text")
        if not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                encoding, text = "not UTF-8", data.decode("cp1252", "replace")
        elif path.suffix.lower() == ".vtt":
            encoding = "UTF-16"
        file = cues.parse(text.lstrip("\ufeff"), path.suffix)
        if encoding:
            self.add(HIGH if file.kind == "vtt" else MEDIUM, "encoding", 1, f"The file is {encoding}. " + ("WebVTT has to be UTF-8." if file.kind == "vtt" else "Players guess, and letters such as ş, ğ, é, or ü can come out wrong.") + " Save it as UTF-8.")
        return file

    def add(self, severity, rule, line, message, evidence=""):
        self.report.add(severity, rule, self.name, line, message, evidence, self.file_lines)

    file_lines = None

    def group(self, severity, rule, found, message, total=0):
        """One finding for all cues with the same fault. `found` is [(line, detail)], the worst first if the order matters."""
        if not found:
            return
        lines = list(dict.fromkeys(line for line, _ in found))
        share = f" ({len(found) / total:.0%})" if total else ""
        rest = f" Lines {', '.join(map(str, lines[:12]))}{' and more' if len(lines) > 12 else ''}." if len(lines) > 1 else ""
        self.add(severity, rule, lines[0], f"{len(found)} subtitle{'s' if len(found) > 1 else ''}{share} {message}{rest}", found[0][1])

    # ---- one file

    def alone(self, file):
        self.file_lines = file.lines
        shown = [c for c in file.cues if c.plain]
        self.report.checked += len(file.cues)
        kinds = {}
        for severity, rule, line, message in file.problems:
            kinds.setdefault(rule, []).append((severity, line, message))
        for rule, found in kinds.items():
            for severity, line, message in found if len(found) <= 3 else found[:1]:
                lines = [f[1] for f in found]
                more = "" if len(found) <= 3 else f" The same on {len(found) - 1} more lines: {', '.join(map(str, lines[1:12]))}{' and more' if len(lines) > 12 else ''}."
                self.add(severity, rule, line, message + more)
        self.times(file)
        self.numbers_of(file)
        self.group(LOW, "empty", [(c.line, "") for c in file.cues if not c.plain], "without text.", len(file.cues))
        broken = [(c.line, c.plain) for c in shown if MOJIBAKE.search(c.plain)]
        if len(broken) >= 2 or any("\ufffd" in d for _, d in broken):
            self.group(HIGH, "damaged-letters", broken, "with letters that were damaged by a wrong encoding. Open the original file as UTF-8 and save it again; do not repair the letters by hand.")
        self.group(MEDIUM, "placeholder", [(c.line, c.plain) for c in shown if PLACEHOLDER.search(c.plain)], "with a gap that somebody left open. Listen to the passage again.")
        self.reading(file, shown)
        self.language(file, shown)

    def times(self, file):
        reverse = [(c.line, f"{cues.clock(c.start)} to {cues.clock(c.end)}") for c in file.cues if c.end <= c.start]
        self.group(HIGH, "ends-before-it-starts", reverse, "with an end that is not after the start, so nobody sees them.")
        order, overlaps, latest, latest_line = [], [], None, 0
        ordered = file.cues if file.kind != "ass" else sorted(file.cues, key=lambda c: c.start)
        for before, cue in zip([None, *ordered], ordered):
            if before is not None and cue.start < before.start and file.kind != "ass":
                order.append((cue.line, f"{cues.clock(cue.start)} after {cues.clock(before.start)}"))
        if order:
            self.group(MEDIUM, "wrong-order", order, "that start earlier than the one before. " + ("WebVTT requires rising start times." if file.kind == "vtt" else "Many players stop or skip there."))
        placed = lambda c: file.kind == "vtt" and re.search(r"\b(?:line|position|region|align):", c.extra) or file.kind == "ass" and "/placed" in c.extra
        last = {}
        for cue in sorted(file.cues, key=lambda c: c.start):
            if cue.end <= cue.start or placed(cue) or not cue.plain:
                continue
            key = cue.extra if file.kind == "ass" else ""
            latest = last.get(key)
            if latest and cue.start < latest.end - 50:
                overlaps.append((cue.line, f"starts {(latest.end - cue.start) / 1000:.2f} s before the subtitle on line {latest.line} ends"))
            if not latest or cue.end > latest.end:
                last[key] = cue
        if len(overlaps) > 0.5 * len(file.cues) and len(overlaps) > 20:
            self.group(LOW, "overlap", overlaps, "that begin while the one before is still shown: rolling captions, as a speech recognition writes them. Good to read along, not to publish; let each subtitle end before the next.", len(file.cues))
            overlaps = []
        self.group(MEDIUM, "overlap", overlaps, "that begin while the one before is still shown. Two texts then stand on top of each other, or one is missing. Fine only when two people speak at once.", len(file.cues))
        if self.args.length:
            late = [(c.line, f"starts at {cues.clock(c.start)}") for c in file.cues if c.start >= self.args.length]
            self.group(HIGH, "after-the-video", late, f"that start after the end of the video ({cues.clock(self.args.length)}). Does the file belong to another cut, or is it shifted?")
            over = [c for c in file.cues if c.start < self.args.length < c.end - 500]
            self.group(LOW, "after-the-video", [(c.line, f"ends at {cues.clock(c.end)}") for c in over], "that end after the video.")

    def numbers_of(self, file):
        if file.kind != "srt":
            return
        numbers = [(c.number, c.line) for c in file.cues]
        if any(n and not n.isdigit() for n, _ in numbers) or sum(not n for n, _ in numbers):
            self.group(LOW, "numbering", [(line, "") for n, line in numbers if not n.isdigit()], "without a number above the time, which SubRip asks for.", len(numbers))
            return
        jumps = [(line, f"{a} is followed by {b}") for (a, _), (b, line) in zip(numbers, numbers[1:]) if int(b) != int(a) + 1]
        if jumps:
            self.add(LOW, "numbering", jumps[0][0], f"The numbers do not count up one by one ({len(jumps)} place{'s' if len(jumps) > 1 else ''}). Players ignore that, but a missing number can mean a deleted subtitle.", jumps[0][1])

    def reading(self, file, shown):
        """Speed, length, and duration, one finding each, because these are limits of a style and no faults."""
        args, usable = self.args, [c for c in shown if c.end > c.start]
        if not usable:
            return
        wide = sum(bool(WIDE.search(c.plain)) for c in usable) > 0.3 * len(usable)
        if wide and not (args.cps or args.chars):
            self.report.note(f"{self.name}: this script has its own limits for speed and line length, which are not built in. Give them with --cps and --chars.")
        else:
            code = languages.named(self.path) or languages.spoken([w for c in usable for w in c.words])[0]
            speed = args.cps or (20 if code in ("en", "") else 17)
            fast = sorted(((len(c.plain) * 1000 / (c.end - c.start), c) for c in usable if len(c.plain) > 10), key=lambda p: -p[0])
            limit = [(c.line, f"{rate:.0f} characters a second: {c.plain}") for rate, c in fast if rate > speed + 0.5]
            much = sum(rate > 1.5 * speed for rate, _ in fast)
            self.group(MEDIUM if much > 0.25 * len(usable) else LOW, "too-fast", limit, f"faster than {speed:g} characters a second. Shorten the text or show it longer; the worst come first.", len(usable))
            width = args.chars or 42
            long = sorted(((max(map(len, c.rows)), c) for c in usable), key=lambda p: -p[0])
            self.group(LOW, "long-line", [(c.line, f"{size} characters: {max(c.rows, key=len)}") for size, c in long if size > width], f"with a line of more than {width} characters. Players break it where they like, or it runs off a phone.", len(usable))
        rows = args.lines or 2
        self.group(LOW, "many-lines", [(c.line, c.plain) for c in usable if sum(map(bool, c.rows)) > rows], f"with more than {rows} lines.", len(usable))
        self.group(LOW, "too-short", [(c.line, f"{(c.end - c.start) / 1000:.2f} s: {c.plain}") for c in usable if c.end - c.start < SHORTEST - 1], "shown for less than 5/6 of a second.", len(usable))
        self.group(LOW, "too-long", [(c.line, f"{(c.end - c.start) / 1000:.1f} s: {c.plain}") for c in usable if c.end - c.start > LONGEST + 1], "shown for more than 7 seconds.", len(usable))
        ordered = sorted(usable, key=lambda c: c.start)
        flicker = [(b.line, f"{b.start - a.end} ms") for a, b in zip(ordered, ordered[1:]) if 0 < b.start - a.end < 80]
        if len(flicker) >= 3:
            self.group(LOW, "flicker", flicker, "that follow the one before after less than 2 frames, which looks like a flicker. Leave 2 frames, or no gap at all.", len(usable))

    def language(self, file, shown):
        stated, (found, share, shares) = languages.named(self.path), languages.spoken([w for c in shown for w in c.words])
        if stated and found and stated != found and share >= 3 * shares[stated]:
            self.add(HIGH, "wrong-language", shown[0].line, f"The name of the file says {languages.SHOWN[stated]}, and the text is {languages.SHOWN[found]}. Was the translation never put in, or is it the wrong file?", shown[0].plain)

    # ---- against the original

    def against(self, file, original, name):
        """Compares a translation with the original, by time and not by number, because translators join and split subtitles."""
        self.file_lines, self.original = file.lines, name
        mine = sorted((c for c in file.cues if c.plain and c.end > c.start), key=lambda c: c.start)
        theirs = sorted((c for c in original.cues if c.plain and c.end > c.start), key=lambda c: c.start)
        if not mine or not theirs:
            self.report.skip(self.name, f"nothing to compare with {name}")
            return
        same = {" ".join(c.words).casefold() for c in theirs if len(c.words) >= 3}
        equal = [c for c in mine if len(c.words) >= 3 and " ".join(c.words).casefold() in same]
        long = [c for c in mine if len(c.words) >= 3]
        if len(equal) > 0.8 * len(long) and len(long) >= 5:
            self.add(HIGH, "not-translated", mine[0].line, f"{len(equal)} of {len(long)} subtitles have the words of {name}. This is a copy of the original, not a translation.", equal[0].plain)
            return
        shift, rate = self.shift(mine, theirs)
        for cue in mine:
            cue.start, cue.end = (cue.start - shift) / rate, (cue.end - shift) / rate
        self.missing(mine, theirs)
        kept = [c for c in equal if not all(w[0].isupper() for w in c.words) and not ADDRESS.search(c.plain)]
        self.group(MEDIUM, "still-original", [(c.line, c.plain) for c in kept], f"with exactly the words of {name}. Were they left out of the translation?", len(mine))
        self.figures(mine, theirs)
        self.addresses(mine, theirs)
        self.names(mine, theirs)
        self.negations(mine, theirs)

    def shift(self, mine, theirs):
        """(offset in ms, rate) of the translation, 0 and 1 when the times agree already."""
        ours, base = [c.start for c in mine], [c.start for c in theirs]
        now = agreement(ours, base)
        if now >= 0.5 or len(ours) < 10 or len(base) < 10:
            return 0, 1
        best = (now, 0, 1.0)
        for rate in (1.0, 25 / 23.976, 24 / 23.976, 25 / 24, 23.976 / 25, 23.976 / 24, 24 / 25):
            scaled = [t / rate for t in ours]
            offset = common_offset(scaled, base)
            score = agreement([t - offset for t in scaled], base)
            if score > best[0] + (0.1 if rate != 1 else 0):
                best = (score, offset * rate, rate)
        score, offset, rate = best
        # By chance about one start in twenty agrees. A real shift stands out clearly, even when the translator cut the text elsewhere.
        if score < 0.15 or score < 2.5 * max(now, 0.03) or score * len(ours) < 10 or abs(offset) < 400 and rate == 1 or abs(offset) > 10_000 and score < 0.4:
            return 0, 1
        self.report.checked += 1
        if rate == 1:
            self.add(HIGH if abs(offset) >= 1000 else MEDIUM, "shifted", mine[0].line, f"All subtitles are {abs(offset) / 1000:.1f} s {'later' if offset > 0 else 'earlier'} than in {self.original}. Move the whole file by that; do not correct single ones. The rest was compared as if it were done.")
        else:
            self.add(HIGH, "other-frame-rate", mine[0].line, f"The times run {abs(rate - 1):.1%} {'slower' if rate > 1 else 'faster'} than in {self.original}, so the distance grows all the way. That comes from a conversion between {'23.976 and 25' if abs(abs(rate - 1) - .042) < .003 else '24 and 25' if abs(rate - 1) > .03 else '23.976 and 24'} frames a second. Convert the whole file.")
        return offset, rate

    def missing(self, mine, theirs):
        """Parts of the original without a translation, and the reverse."""
        starts, longest = [c.start for c in mine], max(c.end - c.start for c in mine)
        run, holes, single = [], [], []

        def close():
            if len(run) >= 5 and run[-1].end - run[0].start >= 15_000:
                holes.append(list(run))
            else:
                single.extend(run)
            run.clear()
        for cue in theirs:
            if len(cue.spoken) < 2:
                continue
            index = bisect_left(starts, cue.end + 200)
            covered = False
            while index > 0 and not covered:
                index -= 1
                if mine[index].start < cue.start - longest - 1000:
                    break
                covered = min(mine[index].end, cue.end) - max(mine[index].start, cue.start) >= 0.25 * (cue.end - cue.start) - 200
            if covered:
                close()
            else:
                run.append(cue)
        close()
        self.report.checked += len(theirs)
        for hole in holes:
            after = next((c for c in reversed(mine) if c.start <= hole[0].start), mine[0])
            self.add(HIGH, "part-missing", after.line, f"{len(hole)} subtitles of {self.original} from {cues.clock(hole[0].start)} to {cues.clock(hole[-1].end)} (lines {hole[0].line} to {hole[-1].line} there) have no translation.", hole[0].plain)
        if single:
            place = next((c for c in reversed(mine) if c.start <= single[0].start), mine[0])
            severity = LOW if len(single) == 1 and len(single[0].words) < 6 else HIGH if len(single) >= 10 and len(single) > 0.2 * len(theirs) and not holes else MEDIUM
            self.add(severity, "cue-missing", place.line, f"{len(single)} subtitle{'s' if len(single) > 1 else ''} of {self.original} with speech ({len(single) / len(theirs):.0%}) ha{'ve' if len(single) > 1 else 's'} no text at {'their' if len(single) > 1 else 'its'} time here. Lines there: {', '.join(str(c.line) for c in single[:12])}{' and more' if len(single) > 12 else ''}. Left out on purpose, or forgotten?", single[0].plain)
        spans = sorted((c.start, c.end) for c in theirs)
        reach, tops = 0, []
        for start, end in spans:
            reach = max(reach, end)
            tops.append(reach)
        extra = []
        for cue in mine:
            index = bisect_left(spans, (cue.end + 200, 0)) - 1
            if (index < 0 or tops[index] <= cue.start - 200) and cue.spoken:
                extra.append((cue.line, cue.plain))
        self.group(LOW, "cue-extra", extra, f"at a time where {self.original} has none, such as a note or a sign, or something that does not belong here.", len(mine))

    def around(self, cues_, starts, cue, reach=4000):
        """The text of the other file from shortly before to shortly after a cue."""
        low = bisect_left(starts, cue.start - 12_000)
        high = bisect_left(starts, cue.end + reach)
        return " ".join(c.plain for c in cues_[low:high] if c.end > cue.start - reach)

    def figures(self, mine, theirs):
        """Numbers above 12, which are written as digits in both languages. Both directions, because a wrong number is also one too many."""
        here, there = [c.start for c in mine], [c.start for c in theirs]
        everything = digits(" ".join(c.plain for c in mine))
        differ, lost = {}, []
        for cue in theirs:
            for text, key, value in figures_in(cue.plain):
                window = self.around(mine, here, cue)
                if not window or value <= 12 or held(key, digits(window)):
                    continue
                own = digits(self.around(theirs, there, cue, 8000))
                others = [f for f in figures_in(window) if f[2] > 12 and f[1] not in own]
                place = next((c for c in reversed(mine) if c.start <= cue.start + 500), mine[0])
                if any(converted(value, key, v, k) for _, k, v in others):
                    continue
                if others:
                    differ.setdefault(place.line, f"{self.original}:{cue.line} has {text}, here it is {others[0][0]}: {place.plain}")
                elif key not in everything:
                    lost.append((place.line, f"{self.original}:{cue.line} has {text}: {cue.plain}"))
        for cue in mine:
            for text, key, value in figures_in(cue.plain):
                if value <= 12 or held(key, digits(self.around(theirs, there, cue, 8000))):
                    continue
                own = digits(cue.plain)
                others = [f for f in figures_in(self.around(theirs, there, cue, 500)) if f[2] > 12 and not held(f[1], own)]
                if others and not any(converted(v, k, value, key) for _, k, v in others):
                    differ.setdefault(cue.line, f"{self.original} has {others[0][0]} there, here it is {text}: {cue.plain}")
        self.group(MEDIUM, "number-differs", sorted(differ.items()), f"with another number than {self.original} at the same time.")
        self.group(LOW, "number-missing", lost, f"without a number that {self.original} has at the same time. It may be written as a word.")

    def addresses(self, mine, theirs):
        have = " ".join(c.plain for c in mine).casefold()
        found = {}
        for cue in theirs:
            for match in ADDRESS.finditer(cue.plain):
                address = match.group().rstrip(".,;:!?)").casefold()
                if re.sub(r"^(?:https?://)?(?:www\.)?", "", address).rstrip("/") not in have:
                    found.setdefault(address, cue)
        for address, cue in list(found.items())[:10]:
            place = next((c for c in reversed(mine) if c.start <= cue.start + 500), mine[0])
            self.add(MEDIUM, "address-missing", place.line, f"{self.original}:{cue.line} names {address}; it is nowhere in the translation. Was it changed, or left out?", place.plain)

    def names(self, mine, theirs):
        """Names that stand several times in the original and never here. Only between languages in Latin letters."""
        text = " ".join(c.plain for c in mine)
        if len(re.findall(r"[A-Za-z]", text)) < 0.6 * len(re.findall(r"[^\W\d_]", text)):
            return
        seen, lower = Counter(), {w.casefold() for c in theirs for w in c.words if w[0].islower()}
        for cue in theirs:
            for match in re.finditer(r"(?<=[a-z,] )[A-Z][a-z]{3,}\b", cue.plain):
                seen[match.group()] += 1
        names = [n for n, count in seen.items() if count >= 2 and n.casefold() not in lower]
        folded = fold(text)
        gone = [n for n in names if fold(n)[:max(4, len(n) - 2)] not in folded]
        if len(names) >= 4 and gone and len(gone) <= 0.4 * len(names):  # else the language has forms of its own
            self.add(LOW, "name-missing", mine[0].line, f"Names that {self.original} has several times and this file never: {', '.join(sorted(gone)[:10])}{' and more' if len(gone) > 10 else ''}. Some have a form of their own in each language; check the rest for spelling.")

    def negations(self, mine, theirs):
        """Pairs with the same times where only one side denies something. Languages express that differently, so this is a list to read."""
        ours = languages.spoken([w for c in mine for w in c.words])[0]
        base = languages.spoken([w for c in theirs for w in c.words])[0]
        if not ours or not base or ours == base:
            return
        starts, found, pairs = [c.start for c in mine], [], 0
        for cue in theirs:
            index = bisect_left(starts, cue.start - 150)
            if index < len(mine) and abs(mine[index].start - cue.start) <= 150 and abs(mine[index].end - cue.end) <= 150:
                pairs += 1
                other = mine[index]
                a, b = (bool(languages.NEGATIVE[code].search(c.plain)) for code, c in ((base, cue), (ours, other)))
                if a != b:
                    found.append((other.line, f"{cue.plain}  |  {other.plain}"))
        if pairs >= 20 and found and len(found) <= 0.15 * pairs:
            self.group(LOW, "negation", found, f"where only one of the two languages says no, not, or never. Most are a matter of style. Read them, because a lost \"not\" turns the meaning around.", pairs)


def fold(text):
    import unicodedata
    text = unicodedata.normalize("NFKD", text.casefold()).replace("ı", "i")
    return "".join(c for c in text if not unicodedata.combining(c))


def digits(text):
    return {re.sub(r"\D", "", m.group()) for m in NUMBER.finditer(text)} | {re.sub(r"\D", "", part) for m in NUMBER.finditer(text) for part in m.group().split(" ")}


def held(key, keys):
    """1,000,000 can be 1 million, and 12,5 the point 12, 5."""
    return key in keys or any(key in k or k in key and len(k) >= 3 for k in keys)


def converted(value, key, other, other_key):
    """Miles became kilometres, degrees changed their scale, or 1980 became the 80s."""
    if len(key) == 4 and other_key == key[2:] or len(other_key) == 4 and key == other_key[2:]:
        return True
    return bool(value and any(abs(other / value / f - 1) < 0.06 for f in CONVERSIONS) or abs(other - (value - 32) / 1.8) < 1.5 or abs(value - (other - 32) / 1.8) < 1.5)


def figures_in(text):
    """[(as written, digits only, value)]; separators do not count, because 1,000.5 is 1.000,5 elsewhere."""
    found = []
    for match in NUMBER.finditer(ADDRESS.sub(" ", text)):
        shown = match.group()
        key = "".join(str(int(c)) for c in shown if c.isdigit())
        parts = re.split(r"[.,:\u00a0\u202f'’ ]", shown)
        value = float("".join(parts)) if all(len(p) == 3 for p in parts[1:]) else float(f"{int(parts[0])}.{parts[1]}") if len(parts) == 2 else float(key)
        found.append((shown, key, value))
    return found


def agreement(times, base):
    """The share of start times that also exist in the other file, within 0.15 s."""
    hits = 0
    for time in times:
        index = bisect_left(base, time - 150)
        hits += index < len(base) and base[index] <= time + 150
    return hits / len(times)


def common_offset(times, base, reach=180_000):
    """The most frequent distance between the two lists of start times."""
    step, votes = 100, Counter()
    for time in times[:: max(1, len(times) // 250)]:
        index = bisect_left(base, time - reach)
        while index < len(base) and base[index] <= time + reach:
            votes[round((time - base[index]) / step)] += 1
            index += 1
    if not votes:
        return 0
    best = max(votes, key=lambda k: (votes[k - 1] + votes[k] + votes[k + 1], -abs(k)))
    near = sorted(d for time in times for d in [time - b for b in base[bisect_left(base, time - best * step - 200):bisect_left(base, time - best * step + 200)]])
    return near[len(near) // 2] if near else best * step


def length(text):
    match = re.fullmatch(r"(?:(?:(\d+):)?(\d+):)?(\d+(?:\.\d+)?)", text.strip())
    if not match:
        raise argparse.ArgumentTypeError("write it like 12:34, 1:02:03, or 754 (seconds)")
    return round(((int(match.group(1) or 0) * 60 + int(match.group(2) or 0)) * 60 + float(match.group(3))) * 1000)


def main():
    parser = argparse.ArgumentParser(description="Checks subtitle files, alone or against the original they were translated from.")
    parser.add_argument("paths", nargs="*", default=["."], help="subtitle files or folders (default: current directory)")
    parser.add_argument("--source", metavar="FILE", help="the subtitles in the original language, to compare the others with")
    parser.add_argument("--length", type=length, metavar="TIME", help="length of the video, such as 12:34")
    parser.add_argument("--cps", type=float, metavar="N", help="most characters a second (default: 20 in English, 17 in other languages)")
    parser.add_argument("--chars", type=int, metavar="N", help="most characters in a line (default: 42)")
    parser.add_argument("--lines", type=int, metavar="N", help="most lines (default: 2)")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("caption-check", "subtitle")
    checker, original, source = Checker(report, args), None, Path(args.source) if args.source else None
    if source:
        try:
            original = cues.parse((apei_report.read_text(source) or "").lstrip("\ufeff"), source.suffix)
        except (OSError, cues.CueError) as error:
            report.skip(source, f"the original cannot be read ({error})")
    for path, name in listed(args, report):
        if source and path.resolve() == source.resolve():
            continue
        checker.file_lines = None
        try:
            file = checker.load(path, name)
        except (OSError, cues.CueError) as error:
            report.skip(name, str(error))
            continue
        checker.alone(file)
        if original:
            checker.against(file, original, source.name)
    if not report.checked and not report.incomplete:
        report.skip(", ".join(args.paths[:3]), "no subtitle file found (.srt, .vtt, .sbv, .ass)")
    return report.finish(args)


def listed(args, report):
    for given in map(Path, args.paths):
        if given.is_dir():
            for name in apei_report.walk(given, args.exclude):
                if Path(name).suffix.lower() in cues.FORMATS:
                    yield given / name, name if str(given) == "." else (given / name).as_posix()
        elif given.is_file():
            yield given, str(given)
        else:
            report.skip(given, "does not exist")


if __name__ == "__main__":
    apei_report.run(main)
