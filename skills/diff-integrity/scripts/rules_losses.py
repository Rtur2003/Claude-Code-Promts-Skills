"""Pairs each assertion that a diff removes with the one that took its place, and reports what was lost or weakened.

A removed assertion is accounted for by one in the same test, or by one that calls the same function. An
added test that has nothing to do with it never counts. HIGH is for a removal that nothing in the diff
explains; a loss with a possible reason is MEDIUM, and the message names the reason. Standard library only."""

import difflib
import re
from bisect import bisect_right
from collections import Counter
from pathlib import PurePosixPath

from assertions import BOUND, EXACT, LITERAL, PARTIAL, PRESENT, TRUTHY, Claim, as_good_as_deleted, called, claims, failing_if, loosened, statement
from fix_claims import is_product, missing_fix
from diff_model import (BLOCK_STRING, BRACES, CODE_EXT, CONFIG_PATH, FIXTURE_DIR, HIGH, IMPORT, MEDIUM, SNAPSHOT_PATH, in_block_string, indent, is_prose, is_test_file, squash,
                        stem, uncomment)
from rules_tests import DEFINITION, EMPTY, FUNCTION, MARKER, METHOD, TOLERANCE, asserts, cannot_fail, first_match, is_case

GROUP = re.compile(r"^\s*(describe|context|suite|feature|t\.Run|Describe|Context|When)\b|^\s*(RSpec\.)?describe\b|@testset\b|^\s*\(testing\b")
WRAPPED_CASE = re.compile(r"^\s*(it|test|specify)(\.\w+)*\(\s*$")
DESCRIBES = re.compile(r"^\s*(RSpec\.)?(describe|context|suite|feature|Describe|Context|When)\b|@testset\b")
SUBTEST = re.compile(r"^\s*\w+\.Run\(")
TITLE = re.compile(r"\b(?:def|func|fn|fun|function|void|Task|class)\s+(?:\([^)]*\)\s*)?(?P<name>\w+)|(?P<quoted>\"[^\"]+\"|'[^']+'|`[^`]+`)|\b(?P<macro>TEST\w*\([^)]*\))")
MANY = re.compile(r"parametri[sz]e|\.each\b|\bfor\b|\brange\b|forEach|\.map\(|rstest|DataRow|InlineData|TestCase\b|TestCaseSource|CsvSource|MethodSource|ValueSource|DataProvider|dataProvider|test_case\(|INSTANTIATE_TEST|TestWith|subTest|\.times\b")

VALUE = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`[^`]*`|(?<![\w.])-?\d[\d_]*(?:\.\d+)?|\b(?:true|false|True|False|null|None|nil)\b")
CONTAINER = re.compile(r"\b(Assert\.(Multiple(Async)?|EnterMultipleScope)|assertAll|assertSoftly|SoftAssertions\.\w+|new AssertionScope)\s*\(")


class Scopes:
    """Which test (or helper) each line of a file belongs to, judged by indentation."""

    def __init__(self, lines, suffix):
        self.owner, self.title, self.comment = {}, {}, set()
        self.root = {}  # header of a subtest -> header of the test around it
        commented = suffix in BRACES and any("/*" in text for text in lines.values())
        stack, fence, quoted, inside, previous = [], BLOCK_STRING.get(suffix), False, False, None
        for number in sorted(lines):
            text = lines[number]
            if previous is not None and number != previous + 1:
                stack, quoted, inside = [], False, False
            previous = number
            if not text.strip():
                continue
            if commented and (inside or re.match(r"\s*/\*", text)):
                self.comment.add(number)
                inside = "*/" not in text
                continue
            if quoted or re.match(r"\s*([)\]{]|\}\s*[)\]])", text):
                self.owner[number] = stack[-1][1] if stack else None
            else:
                depth = indent(text)
                while stack and stack[-1][0] >= depth:
                    stack.pop()
                case = is_case(text, suffix) or bool(WRAPPED_CASE.match(text) or SUBTEST.match(text) or MARKER.match(text) and re.search(r"\)\s*\{", text))
                if case or (not any(entry[2] for entry in stack) and not is_prose(text) and (FUNCTION.search(text) or METHOD.match(text))):
                    if not (MARKER.match(text) and not re.search(r"\)\s*\{", text)):
                        found = TITLE.search(text if not WRAPPED_CASE.match(text) else lines.get(number + 1, ""))
                        self.title[number] = squash(next(filter(None, found.groups()))) if found else squash(text)
                        around = next((entry[1] for entry in stack if not DESCRIBES.match(lines[entry[1]])), number)
                        self.root[number] = around
                        stack.append((depth, number, case and (not GROUP.match(text) or bool(SUBTEST.match(text)))))
                self.owner[number] = stack[-1][1] if stack else None
            if fence and not is_prose(text) and len(fence.findall(text)) % 2:
                quoted = not quoted


class Side:
    """The claims on one side of a diff whose text was touched by it."""

    def __init__(self, file, lines, touched, flags, scopes, helpers, inline, gaps=None):
        self.file, self.lines, self.scopes = file, lines, scopes
        self.claims, self.hollow = [], []
        self.calls = {}
        self.gaps = gaps or {}
        suffix, seen, changed = file.suffix, set(), sorted({*touched, *self.gaps})
        go = suffix == ".go"
        for number in changed:
            for start in range(number - 12, number + (5 if go else 1)):
                if start in seen or start not in lines or start in scopes.comment:
                    continue
                seen.add(start)
                text = lines[start]
                if not asserts(text, suffix) and not (start in touched and helpers and self.calls_helper(text, helpers)):
                    continue
                self.read(start, text, suffix, changed, touched, flags, inline, go)

    @staticmethod
    def calls_helper(text, helpers):
        return bool(helpers.intersection(re.findall(r"(\w+)\s*\(", text))) and not is_prose(text) and not FUNCTION.search(text)

    def read(self, start, text, suffix, changed, touched, flags, inline, go):
        if CONTAINER.search(text):
            return  # it only groups the assertions inside
        whole, last = statement(self.lines, start)
        first, found = start, []
        if go and re.search(r"\b\w+\.(Error|Fatal|Fail)\w*\(", text) and not re.search(r"\b(assert|require)\.", text):
            for above in range(start - 1, start - 5, -1):
                line = self.lines.get(above, "")
                if indent(line) < indent(text) and line.strip():
                    found = failing_if(line, line.strip())
                    first = above if found else start
                    break
        at = bisect_right(changed, last)
        if not at or changed[at - 1] < first:
            return  # the change is next to this statement, not in it
        run = next((flags[n] for n in range(first, last + 1) if n in flags), None) or next((self.gaps[n] for n in range(first, last) if n in self.gaps), None)
        if run is None or inline and not run[1]:
            return
        found = found or claims(whole, suffix) or [Claim(whole)]
        for claim in found:
            claim.number, claim.run, claim.header = start, run[0], self.scopes.owner.get(start)
            claim.scope, claim.root = claim.header, self.scopes.root.get(claim.header)
            hollow = LITERAL.match(claim.subject) and (claim.rank == TRUTHY or LITERAL.match(claim.expected)) or claim.subject and squash(claim.subject) == squash(claim.expected) and "(" not in claim.subject
            if hollow or len(found) == 1 and (first_match(EMPTY(suffix), whole) or cannot_fail(whole, suffix, found)):
                self.hollow.append(claim)
            else:
                claim.place = self
                self.claims.append(claim)

    def names(self, claim):
        """The functions whose result this claim is about. A variable is followed to the call that set it."""
        if claim.names is None:
            claim.names = called(claim.subject or claim.text) if claim.matcher != "raises" else called(claim.text)
            if claim.matcher == "raises" and not claim.names:
                for below in range(claim.number + 1, claim.number + 5):
                    claim.names |= called(self.lines.get(below, ""))
            if not claim.names:
                claim.names = self.source(claim)
        return claim.names

    def source(self, claim):
        root = re.match(r"[$&*]*(?:len\(|set\(|list\(|sorted\(|str\(|bool\()*([A-Za-z_$]\w*)", claim.subject)
        root = root.group(1) if root else ""
        if not root:
            return set()
        key = (root, claim.number)
        if key not in self.calls:
            found, pattern = set(), re.compile(rf"(^|[^\w.]){re.escape(root)}\b[^=;]*?:?=(?!=)\s*(?P<value>.+)$")
            for above in range(claim.number - 1, max(claim.number - 60, claim.header or 0) - 1, -1):
                line = self.lines.get(above)
                if line is None:
                    break
                match = pattern.search(line) if root in line else None
                if match:
                    found = called(match.group("value"))
                    break
            self.calls[key] = found
        return self.calls[key]


def attribute(claim, file):
    """What a claim without a call is about, such as `rv.allow` in `sorted(rv.allow)`. Only useful inside one file."""
    inner = re.match(r"(?:len|set|sorted|list|tuple|str|dict)\((.*)\)$", claim.base)
    subject = inner.group(1) if inner else claim.base
    return (file, subject) if re.fullmatch(r"[A-Za-z_$][\w$]*(\.|->)[\w.$]+", subject) else None


def same_key(claim):
    if claim.rank is None:
        return squash(claim.text)
    return claim.subject, claim.rank, squash(claim.expected), claim.operator


def new_value(old, new):
    """Whether two assertions on the same subject expect different values, not only another spelling of one."""
    before, after = (squash(TOLERANCE.sub("", claim.expected)) for claim in (old, new))
    literals = [VALUE.findall(text) or re.findall(r"^[\w.:]*[A-Z]\w*$", text) for text in (before, after)]
    return before != after and literals[0] != literals[1] and bool(literals[0] and literals[1])


class TestLosses:
    """`report(file, add)` gives the findings of one file."""

    def __init__(self, files):
        self.files, self.sides, self.moved, self.weaker, self.changed, self.rewritten, self.said, self.branches, self.used, self.present = files, {}, {}, {}, {}, {}, {}, {}, {}, {}
        helpers = self.helpers(files)
        for file in files:
            inline = file.suffix in (".rs", ".zig") and not is_test_file(file)
            if inline or is_test_file(file):
                self.sides[id(file)] = self.read(file, helpers, inline)
        for file in files:
            if id(file) in self.sides:
                self.match(file)
        self.cancel_moved()
        self.elsewhere = {}
        for old, new, _ in self.sides.values():
            for claim in new.claims:
                for name in new.names(claim) | {key for key in [attribute(claim, id(new.file))] if key}:
                    self.elsewhere.setdefault(name, []).append(claim)
        self.spent = Counter()
        self.lost = any(old.claims for old, _, _ in self.sides.values())
        code = [f for f in files if f.suffix in CODE_EXT and not is_test_file(f) and not FIXTURE_DIR.search(f.path)]
        names = lambda lines: {m.group("name") for _, text in lines if not is_prose(text) for m in DEFINITION.finditer(text)}
        self.gone = {name for f in code for name in names(f.removed)} - {name for f in files for name in names(f.added)}
        self.moved_out = {squash(text): f.path for f in code for _, text in f.added if asserts(text, f.suffix)}
        self.called = Counter(name for f in files for _, text in f.removed if not is_prose(text) for name in re.findall(r"(\w+)\s*\(", text)) if self.lost else Counter()
        self.data = [f for f in files if re.search(r"test|spec", f.path, re.I) and not is_test_file(f) and not SNAPSHOT_PATH.search(f.path) and not CONFIG_PATH.search(f.path) and f not in code]

    @staticmethod
    def helpers(files):
        """Names of functions, added in test files, that contain an assertion."""
        found = set()
        for file in filter(is_test_file, files):
            for number, text in file.added:
                match = FUNCTION.search(text)
                if match and not IMPORT.match(text) and not is_case(text, file.suffix) and any(asserts(file.new.get(n, ""), file.suffix) for n in range(number + 1, number + 16)):
                    found.add(match.group("name") or match.group("arrow"))
        return found

    @staticmethod
    def read(file, helpers, inline):
        """(old side, new side, {old test: new test})."""
        gone, came = {}, {}
        for index, (block, removed, added) in enumerate(file.edits):
            gone.update((number, ((index, block), in_test)) for number, _, in_test in removed)
            came.update((number, ((index, block), in_test)) for number, _, in_test in added)
        back = {new: old for old, new in file.kept.items()}
        gaps = {}, {}  # places where only the other side has lines: a statement around them changed too
        for index, (block, removed, added) in enumerate(file.edits):
            if removed and not added and removed[0][0] - 1 in file.kept:
                gaps[1][file.kept[removed[0][0] - 1]] = ((index, block), removed[0][2])
            elif added and not removed and added[0][0] - 1 in back:
                gaps[0][back[added[0][0] - 1]] = ((index, block), added[0][2])
        before, after = Scopes(file.old, file.suffix), Scopes(file.new, file.suffix)
        old = Side(file, file.old, gone.keys(), gone, before, (), inline, gaps[0])
        new = Side(file, file.new, came.keys(), came, after, helpers, inline, gaps[1])
        same, votes = {}, {}
        for number, header in before.owner.items():
            if header is not None and number in file.kept and header not in file.kept:
                votes.setdefault(header, Counter())[after.owner.get(file.kept[number])] += 1
        titles = {title: header for header, title in after.title.items()}
        added = [header for header in after.title if header in came]
        for header, title in before.title.items():
            if header in file.kept:
                same[header] = file.kept[header]
            elif title in titles:
                same[header] = titles[title]
            elif votes.get(header) and votes[header].most_common(1)[0][0] is not None:
                same[header] = votes[header].most_common(1)[0][0]
            else:
                block = gone[header][0][1] if header in gone else None
                close = [(difflib.SequenceMatcher(None, title, after.title[other]).ratio(), other) for other in added if came[other][0][1] == block] if len(added) < 200 else []
                if close and max(close)[0] >= 0.7:
                    same[header] = max(close)[1]
        return old, new, same

    def match(self, file):
        """Pairs claims inside one file: first equal ones, then those about the same subject, then by position in the same test."""
        old, new, same = self.sides[id(file)]
        for claim in old.claims:
            claim.root = new.scopes.root.get(same.get(claim.root), None)
            claim.scope = same.get(claim.scope, ("gone", claim.scope)) if claim.scope is not None else None
        free = {id(claim): claim for claim in new.claims}
        kept_here = self.present[id(file)] = {}

        def index(key):
            table = {}
            for claim in new.claims:
                for place in {claim.scope if claim.scope is not None else ("block", claim.run[1]), ("root", claim.root)}:
                    table.setdefault((place, key(claim)), []).append(claim)
            return table

        def take(claim, table, value, accept=lambda other: True):
            places = [claim.scope] if claim.scope is not None else [("block", claim.run[1])]
            for place in places + ([("block", claim.run[1])] if claim.scope is not None else []) + ([("root", claim.root)] if claim.root is not None else []):
                for other in table.get((place, value), ()):
                    if id(other) in free and accept(other):
                        del free[id(other)]
                        return other
            if claim.scope is None:  # the diff does not show the old test, so anything added right there will do
                for other in here.get((claim.run[1], value), ()):
                    if id(other) in free and accept(other):
                        del free[id(other)]
                        return other
            return None

        self.rewritten[id(file)] = rewritten = set()
        weaker, changed = self.weaker.setdefault(id(file), []), self.changed.setdefault(id(file), [])
        # 1. The same claim, wherever it stands in this file.
        equal = Counter(same_key(claim) for claim in new.claims)
        gone, left = Counter(), []
        for claim in old.claims:
            key = same_key(claim)
            if gone[key] < equal[key]:
                gone[key] += 1
            else:
                left.append(claim)
        for claim in new.claims:
            if gone[same_key(claim)] > 0:
                gone[same_key(claim)] -= 1
                free.pop(id(claim))
        # 2. The same subject in the same test. 3. The same function in the same test. 4. The same place in the same test.
        for level, key in enumerate((lambda c: c.subject or squash(c.text), lambda c: c.base, None, lambda c: ("run", c.run[0]))):
            if key:
                table, here = index(key), {}
                for claim in new.claims:
                    here.setdefault((claim.run[1], key(claim)), []).append(claim)
            else:
                table, here = {}, {}
                for claim in new.claims:
                    for name in new.names(claim):
                        table.setdefault((claim.scope if claim.scope is not None else ("block", claim.run[1]), name), []).append(claim)
                        table.setdefault((("root", claim.root), name), []).append(claim)
                        here.setdefault((claim.run[1], name), []).append(claim)
            rest = []
            for claim in left:
                values = [key(claim)] if key else sorted(old.names(claim))
                partner = next(filter(None, (take(claim, table, value) for value in values)), None)
                if not partner:
                    rest.append(claim)
                    continue
                reason = loosened(claim, partner)
                if level >= 2:
                    rewritten.add(claim.scope if claim.scope is not None else ("block", claim.run[1]))
                if level >= 2 and reason and not (claim.rank >= PARTIAL and partner.rank <= TRUTHY or claim.rank == TRUTHY and partner.rank == PRESENT):
                    reason = ""
                if level >= 2 and any(other.rank is not None and other.rank >= claim.rank and other.scope == partner.scope and other.run[0] == partner.run[0] for other in new.claims if reason):
                    reason = ""  # something as strict was added right next to it
                if reason:
                    weaker.append((claim, partner, reason))
                elif level == 0 and claim.rank in (EXACT, PARTIAL) and claim.rank == partner.rank and claim.matcher == partner.matcher != "raises" and new_value(claim, partner):
                    changed.append((claim, partner))
            left = rest
        for claim in new.hollow:  # already reported as an assertion that cannot fail
            replaced = next((other for other in left if other.scope == claim.scope or other.run == claim.run), None)
            if replaced:
                left.remove(replaced)
        self.moved[id(file)] = []
        old.claims = [claim for claim in left if not self.covered(claim, new, file, kept_here) and not (file.suffix == ".go" and self.still_reported(claim, file))]
        new.claims = list(free.values())

    def still_reported(self, claim, file):
        """Go: the message of `t.Errorf` is still there under another condition, or the call that could fail is gone with its check."""
        if id(file) not in self.said:
            self.said[id(file)] = {text for line in file.new.values() if '"' in line and asserts(line, file.suffix) for text in re.findall(r"\"[^\"]{8,}\"", line)}
        said = re.search(r"\"[^\"]{8,}\"", file.old[claim.number])
        if said and said.group() in self.said[id(file)]:
            return True
        if claim.rank == EXACT and re.fullmatch(r"\w*[eE]rr\w*", claim.subject) and re.fullmatch(r"nil|null|", claim.expected):
            near = [text for block, _, added in file.edits if block == claim.run[1] for _, text, _ in added]
            return not any(re.search(rf"\b{claim.subject}\b|,\s*_\s*:?=", text) for text in near)
        return False

    @staticmethod
    def covered(claim, new, file, cache):
        """True when an assertion that is in the new test already says as much."""
        if claim.rank is None or not claim.subject:
            return False
        literals = [text for text in re.findall(r"\"[^\"]{2,}\"|'[^']{2,}'|\d{2,}", claim.expected)]
        place = claim.root if claim.root is not None else claim.scope
        present = cache.get(place)
        if present is None:
            present = []
            if isinstance(place, int):
                for number, owner in new.scopes.owner.items():
                    if (owner == place or new.scopes.root.get(owner) == place) and asserts(file.new[number], file.suffix):
                        present += [(number, c) for c in claims(statement(file.new, number)[0], file.suffix)]
            else:
                present = [(c.number, c) for c in new.claims if c.run[1] == claim.run[1]]
            cache[place] = present
        for _, other in present:
            if other.rank is None:
                continue
            if claim.rank <= TRUTHY and claim.expected != "false" and other.rank >= BOUND and re.match(re.escape(claim.base) + r"($|\.|\[|->|\?)", other.subject):
                return True
            derived = re.match(r"(?:len|max|min|set|sorted|sum|list|tuple|any|all)\((.*)\)$", claim.subject)
            if other.rank == EXACT and other.subject and other.subject in (claim.base, derived and derived.group(1)) and other.subject != claim.subject:
                return True
            if other.rank == EXACT and other.subject != claim.subject and (re.search(rf"(?<![\w.]){re.escape(claim.base)}(?!\w)", other.subject) and len(other.subject) > len(claim.base)
                                                                           or literals and all(text.strip("\"'") in other.expected for text in literals)):
                return True
        return False

    def cancel_moved(self):
        """Claims that now stand, word for word, in another file."""
        arrived = {}
        for _, new, _ in self.sides.values():
            for claim in new.claims:
                arrived.setdefault(same_key(claim), []).append((new, claim))
        for key, (old, _, _) in self.sides.items():
            left = []
            for claim in old.claims:
                waiting = arrived.get(same_key(claim))
                if waiting:
                    new, other = waiting.pop()
                    new.claims.remove(other)
                    self.moved[key].append((claim, new.file))
                else:
                    left.append(claim)
            old.claims = left

    # --- findings -----------------------------------------------------------------------------------------------------

    def report(self, file, add):
        if id(file) not in self.sides:
            return
        old, new, _ = self.sides[id(file)]
        suffix = file.suffix
        silenced = Counter(squash(uncomment(text)) for _, text in file.added if is_prose(text))
        lost = []
        for claim in old.claims:
            text = file.old[claim.number]
            if silenced[squash(text)] > 0:
                silenced[squash(text)] -= 1
                add(HIGH, "weakened-test", file, claim.number, "an assertion was commented out", text)
            else:
                lost.append(claim)
        for number, text in file.removed:
            if is_case(text, suffix) and not GROUP.match(text) and silenced[squash(text)] > 0:
                silenced[squash(text)] -= 1
                add(HIGH, "weakened-test", file, number, "a test was commented out", text)
        self.report_weaker(file, add)
        if file.deleted and is_test_file(file):
            self.report_deleted(file, old, lost, add)
            return
        if lost:
            self.report_lost(file, old, new, lost, add)
        elif self.moved[id(file)] and not new.claims:
            claim, target = self.moved[id(file)][0]
            add(MEDIUM, "moved-test", file, claim.number, f"{len(self.moved[id(file)])} assertion(s) moved to {target.path}; confirm that they still run there")

    def report_weaker(self, file, add):
        for claim, partner, reason in self.weaker.get(id(file), ()):
            severity = HIGH if claim.base == partner.base and as_good_as_deleted(claim, partner) else MEDIUM
            add(severity, "vaguer-assertion", file, partner.number, f"{reason}. Before: `{shorten(claim.text)}`", file.new[partner.number])

    def report_deleted(self, file, old, lost, add):
        cases = [text for _, text in file.removed if is_case(text, file.suffix)]
        total = sum(1 for _, text in file.removed if asserts(text, file.suffix))
        if not cases and not lost:
            return
        message = f"test file deleted ({len(cases)} test case(s), {total} assertion line(s))"
        if self.moved[id(file)]:
            reasons = {"part of it moved to another file" if lost else "the same assertions now appear in another file"}
        elif lost:
            reasons = {self.explain(file, [claim], old) for claim in lost} | {self.answered(claim, old) for claim in lost}
            reasons = {None} if all(self.explain(file, [claim], old) is None and self.answered(claim, old) is None for claim in lost) else reasons - {None}
        else:
            reasons = {self.explain(file, [], old)}
        self.finish(file, 1, "", message, reasons, add)

    def report_lost(self, file, old, new, lost, add):
        groups = {}
        for claim in lost:
            groups.setdefault(claim.scope if claim.scope is not None else ("block", claim.run[1]), []).append(claim)
        unexplained, explained = [], []
        for place, group in groups.items():
            here = [c for c in new.claims if c.scope == place or group[0].root is not None and c.root == group[0].root or (isinstance(place, tuple) and place[0] == "block" or c.scope is None) and c.run[1] == group[0].run[1]]
            if len(here) >= len(group):
                continue  # rewritten in the same test, claim by claim
            reason = "assertions in the same test were rewritten" if here or place in self.rewritten[id(file)] else None
            if not reason and self.redundant(file, group[0]):
                reason = "one branch was removed and the assertions of the other stayed"
            still_there = {same_key(other) for _, other in self.present[id(file)].get(group[0].root if group[0].root is not None else place, ())}
            for claim in group:
                why = reason or ("the same assertion still stands in this test" if same_key(claim) in still_there else None) or self.answered(claim, old) or self.explain(file, [claim], old)
                (explained if why else unexplained).append((claim, why))
        for items, severity in ((unexplained, HIGH), (explained, MEDIUM)):
            if not items:
                continue
            claim = items[0][0]
            count = f"{len(items)} assertions were removed" if len(items) > 1 else "an assertion was removed"
            self.finish(file, claim.number, file.old[claim.number], f"{count}: `{shorten(claim.text)}`", {why for _, why in items}, add)

    @staticmethod
    def finish(file, line, text, message, reasons, add):
        if None in reasons:
            add(HIGH, "weakened-test", file, line, message + (", and nothing in this diff takes its place" if "removed" in message else ""), "")
        else:
            add(MEDIUM, "moved-test", file, line, message + "; " + ", ".join(sorted(reasons)[:3]) + ". Confirm that nothing was dropped", "")

    def answered(self, claim, old):
        """An added assertion elsewhere in the diff that calls the same function and is as strict."""
        for name in sorted(old.names(claim)) + [attribute(claim, id(old.file))]:
            for other in self.elsewhere.get(name, ()):
                if claim.rank is not None and other.rank is not None and other.rank < claim.rank - 5:
                    continue
                side = other.place
                many = MANY.search("\n".join(side.lines.get(n, "") for n in range((other.scope if isinstance(other.scope, int) else other.number) - 6, other.number + 1)))
                named = len(claim.expected) > 4 and LITERAL.match(claim.expected) and claim.expected.strip("'\"") in other.expected
                if many or named or not self.spent[id(other)]:
                    self.spent[id(other)] += 1
                    return f"another assertion on `{name if isinstance(name, str) else name[1]}` was added in {PurePosixPath(side.file.path).name}"
        return None

    def redundant(self, file, claim):
        """A version branch was removed: `if NEW: ... else: ...` became one of the two."""
        if id(file) not in self.branches:
            branch = re.compile(r"\s*(\}\s*)?(else|elif|elseif|except|#else|#elif)\b")
            self.branches[id(file)] = {run for run, (_, removed, _) in enumerate(file.edits) if any(branch.match(text) for _, text, _ in removed)}
            if self.branches[id(file)] and not any(asserts(text, file.suffix) for text in file.new.values()):
                self.branches[id(file)] = set()
        return claim.run[0] in self.branches[id(file)]

    def explain(self, file, lost, old):
        """Why this loss may be fine, or None."""
        if lost and all(in_block_string(file.old, claim.number, file.suffix) for claim in lost):
            return "the removed lines look like code quoted in a string"
        if lost and all(squash(file.old[claim.number]) in self.moved_out for claim in lost):
            return f"the same lines now stand in {self.moved_out[squash(file.old[lost[0].number])]}, which is not a test file"
        if lost and all(self.twin(file, claim) for claim in lost):
            return "the same assertion still stands next to it"
        unused = {self.unused_helper(file, claim.number) for claim in lost}
        if lost and "" not in unused:
            return f"they belong to {', '.join(sorted(unused)[:3])}, which nothing in the diff calls"
        if self.gone:
            blocks = {claim.run[1] for claim in lost}
            key = id(file), tuple(sorted(blocks))
            if key not in self.used:
                self.used[key] = self.gone & {word for block, removed, _ in file.edits if block in blocks or not lost for _, text, _ in removed for word in re.findall(r"\w{4,}", text)}
            gone = sorted(self.used[key])
            if gone:
                return f"the diff also removes `{gone[0]}`, which these lines used"
        if file.deleted:
            name = stem(file.path)
            for other in self.files:
                if other is not file and is_test_file(other) and (other.created or other.renamed_from) and stem(other.path).split(".")[0] == name:
                    return f"{PurePosixPath(other.path).name} is new and covers the same name"
        for other in self.data:
            if len(other.added) >= max(5, len(lost)) and not other.deleted:
                return f"test data was added in {PurePosixPath(other.path).name}"
        return None

    @staticmethod
    def twin(file, claim):
        """True when the test that lost this assertion still shows an identical one."""
        number, removed = claim.number, {n for n, _ in file.removed} if len(file.removed) < 5000 else ()
        key = squash(file.old[number])
        for step in (-1, 1):
            at = number + step
            while at in file.old and not is_case(file.old[at], file.suffix) and abs(at - number) < 200:
                if squash(file.old[at]) == key and at not in removed:
                    return True
                at += step
        return False

    def unused_helper(self, file, number):
        """The name of the removed helper around this line, if the diff removes no call of it. Otherwise an empty string."""
        depth, above = indent(file.old[number]), number - 1
        while above in file.old and depth:
            text = file.old[above]
            if text.strip() and not is_prose(text) and indent(text) < depth:
                depth = indent(text)
                match = METHOD.match(text)
                if match:
                    marked = is_case(text, file.suffix) or MARKER.match(file.old.get(above - 1, "")) or above in file.kept
                    return "" if marked or self.called[match.group("name")] > 1 else f"`{match.group('name')}`"
            above -= 1
        return ""


def shorten(text, limit=90):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


# --- only the expected value changed ----------------------------------------------------------------------------------



def edited_values(file):
    """(line, old text, new text) for lines in which only values differ, such as a row of a table of cases."""
    found = []
    for _, removed, added in file.edits:
        if len(removed) == len(added) <= 40:
            for (_, before, _), (number, after, _) in zip(removed, added):
                if before != after and not is_prose(after) and not IMPORT.match(after) and VALUE.sub("0", before) == VALUE.sub("0", after) and not is_case(after, file.suffix):
                    found.append((number, before, after))
    return found


def changed_expectations(files, losses, messages, add):
    """A new expected value in an otherwise unchanged assertion. Whether it is right, the diff cannot show."""
    paths = [file.path for file in files]
    product = any(is_product(path) for path in paths)
    claim = missing_fix(messages, paths) if messages else ""
    for file in files:
        pairs = losses.changed.get(id(file), [])
        if pairs:
            old, new = pairs[0]
            more = f" (and {len(pairs) - 1} more in this file)" if len(pairs) > 1 else ""
            what = f"only the expected value changed, from {shorten(old.expected, 40)} to {shorten(new.expected, 40)}{more}"
            number, text = new.number, file.new[new.number]
        elif claim and not file.deleted and (is_test_file(file) or SNAPSHOT_PATH.search(file.path) or FIXTURE_DIR.search(file.path)) and (edits := edited_values(file)):
            number, before, text = edits[0]
            what = f"only a value in the test data changed; it was `{shorten(before.strip(), 60)}`"
        else:
            continue
        if claim:
            add(HIGH, "expected-value-changed", file, number, f"the message says \"{shorten(claim, 70)}\", but no product file changed: {what}. Either the test was wrong, then say so, or the bug is still there", text)
        elif not product:
            add(MEDIUM, "expected-value-changed", file, number, f"{what}, and no product file changed; confirm that the new value is right and not only what the code returns", text)
        else:
            add("LOW", "expected-value-changed", file, number, f"{what}; confirm that the change is meant to give this result", text)
