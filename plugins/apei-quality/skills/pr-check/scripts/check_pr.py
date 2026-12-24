#!/usr/bin/env python3
"""Compares what a pull request or commit message says with what the diff really contains.

    check_pr.py description.md --base main      a PR text against everything on this branch
    check_pr.py - --base main < description.md  the same from stdin
    check_pr.py --commit HEAD                   the message of a commit against its own diff
    check_pr.py message.txt                     a commit message against the uncommitted changes
    check_pr.py description.md --patch pr.diff  without a repository

Exit code: 0 = nothing blocking, 1 = the text claims something that is not there, 2 = could not be checked.
Whether the change works, or is fast, cannot be read from a diff; such sentences are listed, not judged.
Offline, runs nothing but read-only git commands. Standard library only.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from apei_code import TEST_PATH, is_generated, language_of, tokenize
from apei_report import Report, add_arguments, git, git_name, merge_base, one_line, read_text
from fix_claims import claimed_fix, is_product

ADD = r"add(?:s|ed|ing)?|introduc(?:e|es|ed|ing)|creat(?:e|es|ed|ing)|implement(?:s|ed|ing)?|new"
REMOVE = r"remov(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|drop(?:s|ped|ping)?"
CHANGE = r"updat(?:e|es|ed|ing)|modif(?:y|ies|ied|ying)|chang(?:e|es|ed|ing)|refactor(?:s|ed|ing)?|renam(?:e|es|ed|ing)|rewrit(?:e|es|ing)|rewrote|extend(?:s|ed|ing)?"
LEAD = r"^(?:[-*+]\s+|\d+[.)]\s+|\[[xX]\]\s+|#+\s+)*(?:\*\*|__)?(?:(?:feat|fix|docs?|test|tests|refactor|chore|perf|build|ci|style)(?:\([^)]*\))?!?:\s*)?" \
       r"(?:(?:this|the)\s+(?:pr|pull request|commit|change|patch)\s+|(?:i|we)(?:'ve| have)?\s+|also\s+|and\s+)*(?:also\s+)?"
CLAIM = re.compile(LEAD + rf"(?:(?P<add>{ADD})|(?P<remove>{REMOVE})|(?P<change>{CHANGE}))\b(?P<rest>.*)", re.I)
UNSURE = re.compile(
    r"\b(not|never|no longer|without|will|would|could|should|might|may|cannot|can't|todo|to do|later|future|follow[- ]?up|separate(?:ly)?|previous(?:ly)?|instead of|already|"
    r"next|plan(?:s|ned)?|consider|if you|used to|upstream|other pr|another pr|depends on|requires?)\b|n't\b", re.I)
STOPS = re.compile(
    r"(?:,|;|\.\s|\s[-–—]\s|:\s|\s\()|\b(?:so|because|since|when|where|which|that|to|in order|for|like|such as|similar|from|via|using|with|by|as|if|based|called by|instead|under|into|on|of|"
    r"and|but|while|after|before|per|than|between|against|inside|within|through|until|over|support|handling|is|are|was|were|if|e\.g\.)\b", re.I)
# After these words the sentence still lists what it adds: "Adds retries, a `--dry-run` flag and unit tests".
GOES_ON = re.compile(r"\s*(?:,|\band\b|\bwith\b|\bplus\b|\bincluding\b|&)\s*", re.I)
# What may stand in front of a name in such a list. A verb there means that a new statement begins: "and `x` uses", "and uses `x`".
IN_A_LIST = re.compile(r"\s*(?:(?:also|an?|the|new|some|optional|its|two|three|four|several|both|matching|corresponding|small|private|public|helper|and|with|plus)\s+)*(?:(?!(?:\w+ed|\w+ing|uses?|calls?|fix\w*|moves?|makes?|allows?|lets?"
                       r"|replaces?|returns?|raises?|passes|keeps?|now|is|are|gets?|sets?|handles?|supports?|avoids?|checks?|ensures?|prevents?|reads?|writes?|runs?|rely|relies|depends?|documents?|mentions?|see|like|matches|improves?|covers?"
                       r"|respects?|wraps?|converts?|switch\w*|leaves?|instead|not|no|existing|current|same|default|if|when|then)\s)[\w-]+\s+){0,2}\0+", re.I)
LISTED = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)(?:\*\*)?`([^`\s]+)`(?:\*\*)?(?:\s*\((?:new|added|modified|updated|changed)\))?\s*(?::|[-–—]\s)")  # "- `src/a.py`: what changed"
SPAN = re.compile(r"``\s?(.+?)\s?``|`([^`\n]+)`")
FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9]*(?:-[a-z0-9]+)*\b(?!-)")
VARIABLE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
FILE = re.compile(r"(?<![\w/.@:-])(?:\.{0,2}/)?(?:[\w.@+-]+/)*[\w@+-][\w.@+-]*\.(?:py|pyi|js|jsx|mjs|cjs|ts|tsx|go|rs|java|kt|kts|cs|rb|php|swift|sol|c|h|cc|cpp|hpp|scala|dart|vue|svelte|css|scss"
                  r"|html|sql|sh|json|ya?ml|toml|ini|cfg|md|mdx|rst|txt|xml|proto|graphql|tf|lock|gradle)(?![\w/])")
TESTS = re.compile(
    r"\b(?:add(?:s|ed|ing)?|wrote|writ(?:e|es|ten)|includ(?:e|es|ed|ing)|introduc(?:e|es|ed)|creat(?:e|es|ed)|extend(?:s|ed)?|with|new)\s+"
    r"(?:(?:a|an|the|some|more|new|few|unit|integration|regression|e2e|end-to-end|snapshot|missing|corresponding|relevant|comprehensive|additional|extra|automated|focused|several|\d+)[\s,]+(?:and\s+)?)*"
    r"tests?\b(?=\s*(?:[.,;:)!]|$|for\b|that\b|to\b|cover|in\b|and\b|which\b|verif|ensur|as\b|coverage|cases?\b))", re.I)
TEST_LINE = re.compile(r"#\[(?:\w+::)*test|@Test\b|@pytest|\bdef test_|\bfunc Test|\b(?:it|test|describe|context)\s*(?:\.\w+)?\(|\bassert|\bexpect\(|\bshould\b|>>> |\[(?:Fact|Theory|TestMethod|TestCase)", re.I)
UNJUDGED = re.compile(
    r"\b(?:(?:all|the|existing|unit)\s+tests?\s+(?:suite\s+)?(?:pass|are green|succeed)|tests? pass|tested (?:locally|manually|on|with|in|and)|manually tested|no (?:breaking|functional|behaviou?ral?|user-facing) changes?|"
    r"backwards?[- ]compatible|\d+(?:\.\d+)?\s?(?:x|%|times)\s+(?:faster|smaller|less|fewer|more|better)|improv(?:es|ed) performance|fully tested|100% coverage|verified (?:that|locally|in|on|with))", re.I)
COMMAND = re.compile(r"(?:^\s*\$?\s*|`|&& ?)(?:(npm|pnpm|yarn|bun) run|(make)) ([\w:.-]+)", re.M)
JUNK = re.compile(r"(?:^|/)(?:\.env(?:\.(?:local|production|development|staging))?|\.DS_Store|Thumbs\.db|npm-debug\.log|yarn-error\.log|settings\.local\.json|id_rsa|id_ed25519|__pycache__/.*|node_modules/.*|\.idea/.*|core\.\d+)$|\.(?:pyc|orig|rej|swp)$")
MANIFEST = re.compile(r"(?:^|/)(?:package\.json|pyproject\.toml|requirements[\w.-]*\.txt|go\.mod|Cargo\.toml|Gemfile|composer\.json|pom\.xml|build\.gradle(?:\.kts)?|Pipfile)$|\.csproj$")
LOCK = re.compile(r"(?:^|/)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|poetry\.lock|uv\.lock|Cargo\.lock|go\.sum|Gemfile\.lock|composer\.lock|Pipfile\.lock|npm-shrinkwrap\.json)$")
DOCS = re.compile(r"(?:^|/)(?:docs?|documentation|website|site|examples?|samples?|www|\.github|\.vitepress|\.storybook|stories|demo)/|\.(?:md|mdx|rst|txt|adoc)$|(?:^|/)conf\.py$", re.I)
WORKFLOW = re.compile(r"(?:^|/)(?:\.github/workflows/|\.gitlab-ci|\.circleci/|Jenkinsfile|azure-pipelines|\.travis)")
MIGRATION = re.compile(r"(?:^|/)(?:migrations?|migrate|alembic/versions)/[^/]+\.(?:sql|py|rb|js|ts|php|go)$")
UNRELATED = (  # what the diff touches, how to notice it in the diff, and the words that mention it
    ("CI configuration", WORKFLOW, None, r"\b(?:ci|cd|workflow|action|actions|pipeline|build|github|runner|release|job|matrix)\b"),
    ("a dependency", MANIFEST, re.compile(r"^\s*[\"']?[@\w./-]+[\"']?\s*(?:[:=]|[<>~^]=?|==|\sv)\s*[\"'{^~<>=]*\d|^\s*(?:gem|implementation|api)\b|<PackageReference|<artifactId>"),
     r"\b(?:dep|deps|dependenc\w+|bump\w*|upgrad\w+|version\w*|package\w*|librar\w+|install\w*|pin\w*|migrat\w+|switch\w*|replac\w+|require\w*|release\w*)\b"),
    ("a database migration", MIGRATION, None, r"\b(?:migrat\w+|schema|column|table|database|db|index|sql|model\w*|field\w*)\b"),
)


class Change:
    """One file of the diff."""

    def __init__(self, path):
        self.path, self.old, self.status, self.added, self.removed, self.numbers, self.binary = path, path, "M", [], [], set(), False


def parse_diff(text):
    changes, current, left, right, number = [], None, 0, 0, 0
    for line in text.split("\n"):
        if left or right:
            if line.startswith("+"):
                current.added.append(line[1:])
                current.numbers.add(number)
                number, right = number + 1, right - 1
            elif line.startswith("-"):
                current.removed.append(line[1:])
                left -= 1
            elif not line.startswith("\\"):
                number, left, right = number + 1, left - 1, right - 1
            continue
        if line.startswith("diff --git "):
            half = line[11:]
            middle = len(half) // 2
            names = (half[:middle], half[middle + 1:]) if half[2:middle] == half[middle + 3:] else (half.split(" b/")[0], "b/" + half.split(" b/")[-1])
            current = Change(clean_name(names[1]) or "")
            current.old = clean_name(names[0]) or ""
            changes.append(current)
        elif line.startswith("--- ") and current is None or line.startswith("--- ") and current and current.numbers and not line.startswith("--- a/" + current.old):
            current = Change("")  # a plain patch without "diff --git" lines
            changes.append(current)
            current.old = clean_name(line[4:])
            current.status = "A" if current.old is None else "M"
        elif line.startswith("+++ ") and current is not None:
            name = clean_name(line[4:])
            if name is None:
                current.status, current.path = "D", current.old or ""  # a damaged patch can name /dev/null twice
            else:
                current.path = name
        elif current is not None:
            match = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if match:
                left, right = (int(g) if g else 1 for g in (match.group(1), match.group(3)))
                number = int(match.group(2))
            elif line.startswith("new file"):
                current.status = "A"
            elif line.startswith("deleted file"):
                current.status = "D"
            elif line.startswith("rename from "):
                current.status, current.old = "R", git_name(line[12:])
            elif line.startswith("rename to "):
                current.path = git_name(line[10:])
            elif line.startswith("Binary files") or line.startswith("GIT binary patch"):
                current.binary = True
    for change in changes:
        change.old = change.old or change.path
    return [change for change in changes if change.path]


def clean_name(name):
    name = git_name(name.split("\t")[0].strip())
    return None if name == "/dev/null" else name[2:] if name[:2] in ("a/", "b/") else name


# --- the text -----------------------------------------------------------------------------------------

def sentences(text):
    """(line number, sentence) of the text's own words: no code blocks, quotes, folded release notes, or trailers."""
    blank = lambda m: "\n" * m.group().count("\n")
    for pattern, close in ((r"<!--.*?-->", "-->"), (r"<details.*?</details>", "</details>")):
        end = text.lower().rfind(close) + len(close)  # behind the last end there is nothing to take out
        text = re.sub(pattern, blank, text[:end], flags=re.S | re.I) + text[end:] if end >= len(close) else text
    text = re.sub(r"(?ms)^([ \t]*)(```|~~~).*?^\1?\s*\2[ \t]*$", blank, text)
    result, previous = [], False
    for number, line in enumerate(text.split("\n"), 1):
        plain = line.strip()
        if not plain or re.match(r">|\||(?:co-authored-by|signed-off-by|reviewed-by|change-id|[\w-]+-by|git-svn-id|cherry picked)\b", plain, re.I) or line.startswith(("    ", "\t")) and not re.match(r"\s*(?:[-*+]|\d+[.)])\s", line):
            previous = False
            continue
        starts = re.match(r"[-*+#]|\d+[.)]\s", plain) or not previous
        if starts or not result:
            result.append([number, plain])
        else:
            result[-1][1] += " " + plain  # a wrapped line continues the sentence above
        previous = not plain.startswith("#")
    units = []
    for number, block in result:
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", block):
            if not re.match(r"[-*+]\s+\[ \]", part) and not re.match(r"[-*+]\s+\[ \]", block):
                units.append((number, part[:3000]))
    return units


def claims(units):
    """(line, kind, name, sentence): kind is add, remove, or change, and name is what the sentence says it happened to."""
    found = []
    for number, unit in units:
        listed = LISTED.match(unit)
        if listed and nature(listed.group(1)) == "file" and not UNSURE.search(unit):
            found.append((number, "change", "file", listed.group(1), unit))
            continue
        if UNSURE.search(unit) or unit.rstrip().endswith(("?", ":")) and "`" not in unit or re.match(r"\W*(?:revert|merge|bump)\b", unit, re.I):
            continue
        match = CLAIM.match(unit)
        if not match:
            continue
        verb = next(kind for kind in ("add", "remove", "change") if match.group(kind))
        rest = match.group("rest")
        shielded = SPAN.sub(lambda m: "\0" * len(m.group()), rest)
        stop = STOPS.search(shielded)
        head = rest[:stop.start() if stop else len(rest)]
        # "add `a`, `b` and `c`" goes on after the comma, as long as only names follow
        tail = re.match(r"(?:[\s,]|and|\0)*", shielded[len(head):]).end() if stop and shielded[stop.start():stop.end()] in (",", "and") and "`" in head else 0
        head = rest[:len(head) + tail]
        if match.group("add"):
            head = add_list(rest, shielded, rest[:stop.start() if stop else len(rest)])
        names = [(a or b).strip() for a, b in SPAN.findall(head)]
        bare = SPAN.sub(" ", head)
        names += FILE.findall(bare) + FLAG.findall(bare) + VARIABLE.findall(bare)
        for name in dict.fromkeys(names):
            kind = nature(name)
            if kind:
                found.append((number, verb, kind, name, unit))
    return found


def add_list(rest, shielded, head):
    """`head` and the further members of the list: "retries, a `--dry-run` flag and `send()`" names two things that were added."""
    position, parts = len(head), [head]
    while more := GOES_ON.match(shielded, position):
        start = more.end()
        stop = STOPS.search(shielded, start)
        end = stop.start() if stop else len(shielded)
        if IN_A_LIST.match(shielded, start, end):
            parts.append(rest[start:end])
        elif re.match(r"\s*(?:\w+(?:s|es)|\w+ed)\s+\S", shielded[start:end]) and "\0" in shielded[start:end]:
            break  # a verb begins the next statement
        if end <= start:
            break
        position = end
    return " ".join(parts)


def nature(name):
    """file, name, or None when the text in backticks cannot be looked up in a diff."""
    if FILE.fullmatch(name) or re.fullmatch(r"(?:[\w.@+-]+/)+[\w.@+-]+", name) and "." in name.rsplit("/", 1)[-1]:
        return None if re.search(r"^[\w-]+\.(?:js|io|ts)$", name) and name[0].isupper() or name.lower() in ("node.js", "next.js", "vue.js", "package.json") else "file"
    if re.search(r"\s", name) and not re.match(r"--[\w-]+[ =]\S+$", name) or len(name) > 80 or "*" in name or "..." in name or "{" in name or "<" in name and ">" not in name:
        return None
    return "name" if len(core(name)) >= 3 else None


def core(name):
    """The part of a name to search for: `Cart.total(x)` is `total`, `--dry-run=1` is `--dry-run`."""
    flag = re.match(r"--?[\w-]+", name)
    if flag:
        return flag.group().rstrip("-")
    words = re.findall(r"[\w$-]+", re.sub(r"\(.*|<.*|\[.*|=.*", "", name)) or re.findall(r"[\w$-]+", name)
    return words[-1].strip("-") if words else ""


# --- the checks ---------------------------------------------------------------------------------------

class Lookup:
    def __init__(self, changes, root, ref, text=""):
        self.changes, self.root, self.ref = changes, root, ref
        self.elsewhere = [":/", f":(exclude,top,literal){text}"] if text else []  # the description proves nothing about itself
        self.added = "\n".join(line for c in changes for line in c.added)
        self.removed = "\n".join(line for c in changes for line in c.removed)
        self.paths = {c.path for c in changes} | {c.old for c in changes}
        self.names = "\n".join(sorted(self.paths))
        self.binary = any(c.binary for c in changes)
        self.squeezed, self.known, self.listing = {}, {}, None

    def loose(self, word, *places):
        """True when the word is in added, removed, or names, also inside a longer name or in another spelling: dry_run, dryRun, --dry-run."""
        squeeze = lambda text: re.sub(r"[-_]", "", text).lower()
        for place in places:
            if place not in self.squeezed:
                self.squeezed[place] = squeeze(getattr(self, place))
        return any(squeeze(word) in self.squeezed[place] for place in places)

    def file(self, name):
        name = "/" + re.sub(r"^(\./|/)", "", name).lower()
        return any(("/" + p).lower().endswith(name) for p in self.paths)

    def in_repository(self, name, is_file):
        if self.root is None:
            return None
        if is_file:
            if self.listing is None:
                self.listing = git(self.root, "ls-tree", "-r", "--name-only", self.ref) if self.ref else git(self.root, "ls-files", "-co", "--exclude-standard")
            listed = self.listing
            if listed is None:
                return None
            name = "/" + re.sub(r"^(\./|/)", "", name).lower()
            return any(("/" + p).lower().endswith(name) for p in listed.split("\n"))
        if name.lower() not in self.known:
            self.search([name])
        return self.known[name.lower()]

    def search(self, words):
        """Looks all words up in the repository with one git command."""
        words = sorted({w.lower() for w in words} - set(self.known))
        for start in range(0, len(words), 200):
            some = words[start:start + 200]
            patterns = [part for word in some for part in ("-e", word)]
            found = git(self.root, "grep", "-I", "-h", "-o", "-i", "-F", *patterns, *([self.ref] if self.ref else ["--untracked", "--", *self.elsewhere])) or ""
            text = "\n".join({line.lower() for line in found.split("\n")})
            self.known.update({word: word in text for word in some})


def check_claims(units, lookup, report, path, lines):
    judged, told = 0, set()
    for number, verb, kind, name, unit in claims(units):
        judged += 1
        if kind == "file":
            if lookup.file(name):
                continue
            here = lookup.in_repository(name, True)
            told.add(name)
            if here is False and verb != "remove":
                report.add("HIGH", "phantom-file", path, number, f"The text says `{name}` was {past(verb)}, but no such file is in the diff or in the repository. "
                           "Correct the text, or add the file that is missing.", unit)
            else:
                report.add("MEDIUM", "claim-not-in-diff", path, number, f"The text says `{name}` was {past(verb)}, but the diff does not touch it.", unit)
            continue
        word = core(name)
        if verb == "change" or lookup.binary or lookup.loose(word, "added", "removed", "names"):
            continue  # "fix `total`" may well be a change in the code around it
        here = lookup.in_repository(word, False)
        if verb == "add" or here is not False:  # removed, and never there: check_names lists it
            told.add(name)
        if verb == "add" and here is False:
            report.add("HIGH", "phantom-name", path, number, f"The text says `{name}` was added, but `{word}` is neither in the diff nor anywhere in the repository. "
                       "Correct the text, or add the part that is missing.", unit)
        elif verb == "add":
            report.add("MEDIUM", "claim-not-in-diff", path, number, f"The text says `{name}` was added, but no added line contains `{word}`"
                       + (". It exists in the repository, so it was probably there before." if here else "."), unit)
        elif here:
            report.add("MEDIUM", "claim-not-in-diff", path, number, f"The text says `{name}` was removed, but no removed line contains `{word}` and the repository still does.", unit)
    return judged, told


def check_names(units, lookup, report, path, told):
    """Names in backticks that exist nowhere: a slip, an invented name, or something outside this repository."""
    if lookup.root is None:
        return
    candidates = {}
    for number, unit in units:
        for name in (a or b for a, b in SPAN.findall(unit)):
            name = name.strip()
            word = core(name)
            telling = re.search(r"[a-z][A-Z]|[a-z0-9]_[a-z0-9]|\(\)$", name) and re.fullmatch(r"[\w.:#()$]+", name)
            if telling and name not in told and nature(name) == "name" and len(word) >= 5 and word not in candidates and not lookup.loose(word, "added", "removed", "names"):
                candidates[word] = (number, name)
    lookup.search(candidates)
    missing = [place for word, place in candidates.items() if not lookup.in_repository(word, False)]
    if missing:
        report.add("LOW", "unknown-names", path, missing[0][0], f"Neither the diff nor the repository contains {', '.join(f'`{name}`' for _, name in missing[:8])}. "
                   "Fine if they belong to another project; otherwise the text names something that does not exist.")


def past(verb):
    return {"add": "added", "remove": "removed", "change": "changed"}[verb]


def about_tests(path):
    """Wider than TEST_PATH: test_helpers.go and testing/util.py count as tests here."""
    return bool(TEST_PATH.search(path) or re.search(r"(?i:(^|[/_.-])(tests?|specs?|testing|testsuite|__tests__|cypress|e2e)([/_.-]|$))|Tests?\b", path))


def check_tests(units, changes, report, path):
    tested = any(about_tests(c.path) for c in changes if c.status != "D") \
        or any(TEST_LINE.search(line) for c in changes if language_of(c.path) for line in c.added)
    if any(re.match(LEAD + rf"(?:{REMOVE})\s+(?:\S+\s+)?`?(?:\S*/)?\S*test", unit, re.I) for _, unit in units):
        return  # a squashed message: one commit added the tests, a later one took them out again
    for number, unit in units:
        match = TESTS.search(unit) or adds_tests(unit)
        if not match or UNSURE.search(unit) or re.search(
                r"\bno (?:new |added |unit )?tests?\b|\btests?\b.*\bto (?:the )?(?:sdist|wheel|package|tarball|ci|workflow|matrix|build|makefile|tox|nox)\b", unit, re.I):
            continue
        if not tested:
            report.add("HIGH", "tests-claimed", path, number, "The text says tests were added, but the diff changes no test file and adds no test. "
                       "Add them, or take the sentence out.", unit)
            return


def adds_tests(unit):
    """ "Adds retries, a flag and unit tests." Looks only at the list after "adds", not behind "to", "for", or "so that"."""
    match = CLAIM.match(unit)
    if not match or not match.group("add"):
        return None
    shielded = SPAN.sub(lambda m: "\0" * len(m.group()), match.group("rest"))
    position = 0
    while True:
        stop = STOPS.search(shielded, position)
        part = shielded[position:stop.start() if stop else len(shielded)]
        if position and re.fullmatch(r"\s*(?:(?:an?|the|some|more|new|few|unit|integration|regression|e2e|end-to-end|snapshot|missing|matching|corresponding|relevant|comprehensive|additional|extra|automated|focused|several|\d+)[\s,]+)*tests\W*", part, re.I):
            return True
        more = GOES_ON.match(shielded, stop.start()) if stop else None
        if not more or more.end() <= position:
            return None
        position = more.end()


PROSE = re.compile(r"\.(?:md|mdx|rst|adoc|txt)$", re.I)
ABOUT_TESTS = re.compile(r"\b(?:tests?|testing|testdata|specs?|flak\w+|docs?|documentation|typos?|readme|changelog|ci|snapshots?|fixtures?|mocks?)\b|\bTest[A-Z]\w+|\btest_\w+", re.I)
REFERENCE = re.compile(r"\W*(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?)\W*(?:(?:(?:[\w.-]+/[\w.-]+)?#\d+|https?://\S+|issues?|and|,)\W*)+", re.I)  # "Fixes #123": the text above it says what


def check_fix(units, title, changes, report, path):
    """The text says that a bug was fixed, and no file of the product changed: the test was made to agree with the bug."""
    if any(is_product(c.path) or is_product(c.old) for c in changes) or not all(about_tests(c.path) or PROSE.search(c.path) for c in changes):
        return  # a workflow or a packaging file can be the thing that was fixed
    if title and ABOUT_TESTS.search(title):
        return  # "Fix flaky login test", with details below
    number, unit = next(((n, u) for n, u in [*units, (0, title)] if u and not REFERENCE.fullmatch(u) and not ABOUT_TESTS.search(u) and not UNSURE.search(u) and claimed_fix([re.sub(r"^(?:[-*+#]|\d+[.)]|\[[xX]\]|\s)+", "", u)])), (0, ""))
    if not unit:
        return
    altered = [c for c in changes if about_tests(c.path) and c.status != "D" and any(line.strip() for line in c.removed) and any(line.strip() for line in c.added)]
    only = "tests" if all(about_tests(c.path) for c in changes) else "tests and documentation" if any(about_tests(c.path) for c in changes) else "documentation and settings"
    if altered:
        report.add("HIGH", "fix-only-in-tests", path, number, f"The text says that something was fixed, but the diff changes only {only}, and it rewrites lines in {altered[0].path}. If the program was wrong, it still is, and the test now "
                   "agrees with it. Fix the program, or say that the test was wrong.", unit)
    else:
        report.add("MEDIUM", "fix-not-in-diff", path, number, f"The text says that something was fixed, but the diff changes only {only}. Add the fix, or say what the change really does.", unit)


def check_commands(text, root, ref, report, path):
    if root is None or not COMMAND.search(text):
        return
    listed = (git(root, "ls-tree", "-r", "--name-only", ref) if ref else git(root, "ls-files", "-co", "--exclude-standard")) or ""
    content = (lambda name: git(root, "show", f"{ref}:{name}")) if ref else (lambda name: read_text(root / name))
    scripts, targets, manifests, unclear = set(), set(), 0, False
    for name in listed.split("\n"):
        last = name.rsplit("/", 1)[-1]
        if last == "package.json" and manifests < 200:
            try:
                scripts |= set((json.loads(content(name) or "{}").get("scripts") or {}))
                manifests += 1
            except (ValueError, AttributeError):
                unclear = True
        elif last in ("Makefile", "makefile", "GNUmakefile") or name.endswith(".mk"):
            made = content(name) or ""
            targets |= {t for row in re.findall(r"^([^\s#:=][^:=\n]*):(?!=)", made, re.M) for t in row.split()}
            unclear = unclear or bool(re.search(r"^-?include\b|^[^\n:]*%[^\n:]*:|\$\(eval", made, re.M))
    told = set()
    for number, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith(">"):
            continue
        for match in COMMAND.finditer(line):
            name = match.group(3)
            known, kind = (targets, "make") if match.group(2) else (scripts, match.group(1))
            if unclear or not known or name in known or name in told or name.startswith("-") or match.group(2) and not re.search(r"`\s*make |^\s*\$?\s*make \S+\s*$", line):
                continue
            told.add(name)
            what = "No Makefile has this target" if kind == "make" else "No package.json has this script"
            report.add("MEDIUM", "unknown-command", path, number, f"`{match.group().strip(' `$&')}` does not exist. {what}, so a reviewer cannot follow the text.", line)


def real_code(change, content):
    """The added lines that are code, not comments, blank lines, or docstrings."""
    lang = language_of(change.path)
    if not lang or content is None:
        return set()
    tokens, first = tokenize(content, lang), {}
    for token in tokens:
        first.setdefault(token.line, token)
    return {line for line, token in first.items() if line in change.numbers and not (token.kind == "string" and lang == "python")}


def check_shape(title, text, changes, content, report):
    kind = re.match(r"(docs?|tests?)(?:\([^)]*\))?:", title, re.I)
    if kind:
        wanted = kind.group(1).lower().rstrip("s")
        outside = [c for c in changes if c.status != "D" and not DOCS.search(c.path) and not about_tests(c.path) and language_of(c.path)]
        for change in outside:
            code = real_code(change, content(change.path))
            if len(code) >= 3:
                report.add("MEDIUM", "type-mismatch", change.path, min(code), f"The title says \"{kind.group(1)}\", but this file gets {len(code)} new lines of code. A reader who trusts the "
                           "title skips them, and release tools leave them out of the changelog.", title)
                break
    lines = lambda c: len(c.added) + len(c.removed)
    own = [c for c in changes if not LOCK.search(c.path) and not is_generated(c.path, "\n".join(c.added[:40])) and not c.binary]
    size = sum(map(lines, own))
    if size > 1000 and not (kind or all(c.status == "R" or not c.added or not c.removed for c in own) and sum(len(c.added) for c in own) < 200):
        largest = sorted(own, key=lines, reverse=True)[:3]
        report.add("LOW", "large-change", "", 0, f"{size} changed lines in {len(own)} files, without lock and generated files. Consider splitting it. "
                   f"Largest: {', '.join(f'{c.path} ({lines(c)})' for c in largest)}.")
    source = [c for c in own if language_of(c.path) and not MIGRATION.search(c.path)]
    for what, where, pattern, words in UNRELATED:
        touched = [c for c in changes if where.search(c.path) and (pattern is None or any(pattern.search(line) for line in c.added))]
        if touched and source and len(touched) < len(changes) and not re.search(words, text, re.I):
            report.add("LOW", "not-mentioned", touched[0].path, 0, f"The diff also changes {what}, and the text does not say so. Mention it, or move it to its own pull request.")
    for change in changes:
        if change.status == "A" and JUNK.search(change.path):
            report.add("MEDIUM", "stray-file", change.path, 0, "This looks like a local or generated file that was added by accident. Remove it and add it to .gitignore."
                       + (" If it holds a password, change the password: it stays in the history." if ".env" in change.path or "id_" in change.path else ""))
    changed = {c.path for c in changes}
    for change in changes:
        folder = change.path.rpartition("/")[0]
        if LOCK.search(change.path) and lines(change) > 20 and not any(MANIFEST.search(p) for p in changed) and not re.search(r"\b(lock|dep|bump|updat|upgrad|refresh|audit|vulnerab|security)", text, re.I):
            report.add("LOW", "not-mentioned", change.path, 0, f"The lock file changes ({lines(change)} lines), but no manifest does{' in ' + folder if folder else ''}, and the text does not say why.")


# Every setting that changes the form of a diff is named, because it can come from the user's configuration.
DIFF = ("--no-color", "--no-ext-diff", "--no-textconv", "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short")


def load_change(args, report):
    """(text, name of the text, changes, repository root, ref for lookups, reader of a file) or None."""
    here = Path(args.root).resolve()
    top = git(here, "rev-parse", "--show-toplevel") if here.is_dir() else None
    root = Path(top.strip()).resolve() if top else None
    ref, name = None, "commit message" if args.commit else args.text or ""
    if args.commit:
        text = git(root, "log", "-1", "--format=%B", args.commit) if root else None
        show = ("show", "--format=", *DIFF, "-m", "--first-parent", args.commit)
        diff = git(root, *show) if root else None
        again = lambda paths: git(root, "--literal-pathspecs", *show[:1], "--text", *show[1:], "--", *paths)
        if text is None or diff is None:
            return report.skip(args.commit, "is not a commit here")
        ref = args.commit
    else:
        try:
            text = sys.stdin.read() if args.text == "-" else read_text(Path(args.text))
        except OSError:
            text = None
        name = "stdin" if args.text == "-" else args.text
        if text is None:
            return report.skip(args.text, "could not be read")
        if args.patch:
            diff, root = read_text(Path(args.patch)), None
            if diff is None:
                return report.skip(args.patch, "could not be read")
        else:
            if root is None:
                return report.skip(args.root, "not a git repository. Pass the diff with --patch")
            start = merge_base(root, args.base) if args.base else "HEAD"
            diff = git(root, "diff", *DIFF, start, "--") if start else None
            again = lambda paths: git(root, "--literal-pathspecs", "diff", "--text", *DIFF, start, "--", *paths)
            if diff is None:
                return report.skip(args.root, f"git could not compare with {args.base or 'HEAD'}")
    if not text.strip():
        return report.skip(name, "the text is empty")
    changes = parse_diff(diff)
    reader = (lambda p: git(root, "show", f"{ref}:{p}")) if ref else (lambda p: read_text(root / p)) if root else (lambda p: None)
    hidden = [c for c in changes if c.binary and root and "\0" not in (reader(c.path) or "\0")]
    if hidden:  # an attribute such as `-diff` in .gitattributes takes the lines out of the diff, not out of the change
        plain = {c.path: c for c in parse_diff(again([c.path for c in hidden]) or "") if not any("\0" in line for line in c.added)}
        changes = [plain.get(c.path, c) if c in hidden else c for c in changes]
    if root and not ref:
        for new in filter(None, (git(root, "ls-files", "-z", "-o", "--exclude-standard") or "").split("\0")):
            if (root / new).resolve() == Path(name).resolve():
                continue  # the text itself
            change, body = Change(new), read_text(root / new)
            change.status, change.binary, change.added = "A", body is None, (body or "").splitlines()
            change.numbers = set(range(1, len(change.added) + 1))
            changes.append(change)
        changes = [c for c in changes if own_path(root, name) != c.path]
    if not changes:
        return report.skip("the diff", "it is empty")
    return text, name, changes, root, ref, reader


def own_path(root, name):
    """The path of the text inside the repository, or "" when it comes from elsewhere."""
    file = Path(name).resolve()
    return file.relative_to(root).as_posix() if name and file.is_file() and file.is_relative_to(root) else ""


def check(args, report):
    loaded = load_change(args, report)
    if not loaded:
        return
    text, name, changes, root, ref, reader = loaded
    text = text.replace("\r\n", "\n")
    units, report.checked = sentences(text), len(changes)
    title = args.title or next((line.strip().lstrip("# ") for line in text.split("\n") if line.strip()), "")
    if args.title:
        units.insert(0, (0, args.title))
    lookup = Lookup(changes, root, ref, own_path(root, name) if root and not ref else "")
    judged, told = check_claims(units, lookup, report, name, text.split("\n"))
    check_names(units, lookup, report, name, told)
    check_fix(units, title, changes, report, name)
    check_tests(units, changes, report, name)
    check_commands(text, root, ref, report, name)
    check_shape(title, f"{title}\n{text}", changes, reader, report)
    if root is None:
        report.note("Without a repository, names that are missing from the diff could not be looked up elsewhere.")
    report.note(f"Looked up {judged} name(s) that the text says were added, changed, or removed, in a diff of {len(changes)} file(s).")
    open_claims = [(n, u) for n, u in units if UNJUDGED.search(u)]
    if open_claims:
        report.note("A diff cannot show whether these are true. Ask for the command and its output:")
        for number, unit in open_claims[:6]:
            report.note(f"  line {number}: {one_line(unit, 140)}")


def main():
    parser = argparse.ArgumentParser(description="Compare what a pull request or commit message says with what the diff contains.")
    parser.add_argument("text", nargs="?", help="file with the PR text or commit message, or - for stdin")
    parser.add_argument("--base", help="branch or commit the pull request goes to (default: uncommitted changes)")
    parser.add_argument("--commit", metavar="REF", help="check the message of this commit against its own diff")
    parser.add_argument("--patch", metavar="FILE", help="read the diff from a file instead of git")
    parser.add_argument("--title", help="title of the pull request, when the file holds only the body")
    parser.add_argument("--root", default=".", help="folder of the project (default: here)")
    add_arguments(parser)
    args = parser.parse_args()
    if bool(args.text) == bool(args.commit):
        parser.error("pass either a text file (or -) or --commit REF")
    report = Report("pr-check", "changed file")
    check(args, report)
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
