"""Finds tests that replace the function they claim to test, and then check the replacement. Standard library only."""

import re
from pathlib import PurePosixPath

from assertions import called, claims, statement
from diff_model import JS, MEDIUM, is_prose, stem
from rules_losses import Scopes, Side
from rules_tests import asserts

MOCK_MODULE = re.compile(r"\b(vi|jest)\.(mock|doMock|unstable_mockModule)\(\s*(import\(\s*)?['\"](?P<path>[^'\"]+)['\"]")
OWN_PATH = (".", "@/", "~/", "#", "src/")
REAL_PARTS = re.compile(r"importOriginal|importActual|requireActual|\bspy:\s*true|=>\s*\(?\{\s*\.\.\.")
SPY = re.compile(r"\b(?:vi|jest|sinon)\.(?:spyOn|stub)\(\s*(?P<owner>[\w.]+)\s*,\s*['\"](?P<name>\w+)['\"]\s*\)\s*\.\s*(?:mock(?:Return|Resolved|Rejected|Implementation)\w*|returns|resolves)\(")
PY_PATCH = re.compile(r"\bpatch\(\s*['\"](?P<path>[\w.]+)\.(?P<name>\w+)['\"]|\b(?:patch\.object|monkeypatch\.setattr)\(\s*(?P<owner>[\w.]+)\s*,\s*['\"](?P<attribute>\w+)['\"]|\bmonkeypatch\.setattr\(\s*['\"](?P<whole>[\w.]+)\.(?P<last>\w+)['\"]")


def imported(lines, path):
    """The names that this file imports from a module, and the names under which it holds the module as a whole."""
    names, wholes, target = set(), set(), re.escape(re.sub(r"\.\w{1,3}$", "", path))
    text = "\n".join(lines[number] for number in sorted(lines))
    for match in re.finditer(rf"import\s+(?P<what>[^;'\"]+?)\s+from\s+['\"]{target}(?:\.\w+)?['\"]|(?:const|let|var)\s+(?P<required>[^=;]+?)\s*=\s*(?:await\s+)?(?:require|import)\(\s*['\"]{target}(?:\.\w+)?['\"]", text):
        what = match.group("what") or match.group("required")
        inside = re.search(r"\{([^}]*)\}", what)
        names |= {part.split(" as ")[-1].split(":")[-1].strip().removeprefix("type ") for part in inside.group(1).split(",") if part.strip()} if inside else set()
        wholes |= set(re.findall(r"\*\s+as\s+(\w+)", what)) | (set() if inside else set(re.findall(r"^\s*(\w+)\s*$", what)))
    return names, wholes


def mocked_subjects(added, add):
    """One finding for each mock in the added lines that stands in for the code under test."""
    file = added.file
    if file.suffix in JS:
        mocks = [(number, match) for number, text in added.lines if not is_prose(text) and (match := MOCK_MODULE.search(text) or SPY.search(text))]
    elif file.suffix == ".py":
        mocks = [(number, match) for number, text in added.lines if not is_prose(text) and (match := PY_PATCH.search(text))]
    else:
        return
    if not mocks or len(file.new) > 20000:
        return
    checked = CheckedCalls(file)
    own = stem(file.path)
    for number, match in mocks:
        text, found = file.new[number], ""
        if file.suffix == ".py":
            name = match.group("name") or match.group("attribute") or match.group("last")
            scope = decorated(file, number) if text.lstrip().startswith("@") else checked.scopes.owner.get(number)
            owner = match.group("owner")
            if name in checked.names.get(scope, ()) and (not owner or re.search(rf"\b{re.escape(owner)}\.{name}\s*\(", checked.text.get(scope, ""))):
                found = f"`{name}`"
            elif (match.group("path") or "").split(".")[-1].lower() == own and re.search(rf"\bdef\s+test_{name}\b", file.new.get(scope, "") if scope else ""):
                found = f"`{name}`"
        elif match.re is SPY:
            scope = checked.scopes.owner.get(number)
            if match.group("name") in checked.names.get(scope, ()):
                found = f"`{match.group('name')}`"
        elif match.group("path").startswith(OWN_PATH):
            whole = statement(file.new, number, 30)[0]
            names, _ = imported(file.new, match.group("path"))
            partial = bool(REAL_PARTS.search(whole))
            used = sorted(name for name in names if any(name in there for there in checked.names.values()) and (not partial or re.search(rf"\b{re.escape(name)}\s*[:(]", whole)))
            if used:
                found = f"`{used[0]}`"
            elif not partial and PurePosixPath(match.group("path")).name.split(".")[0].replace("-", "_").lower() == own != "index":
                found = "the module that this test is named after"
        if found:
            add(MEDIUM, "mocked-subject", file, number, f"this replaces {found} by a mock, and the test then checks what comes back from it; so it may only check the mock", text)


class CheckedCalls:
    """For each test of a file: the functions whose results its assertions check."""

    def __init__(self, file):
        self.scopes = Scopes(file.new, file.suffix)
        self.names, self.text = {}, {}
        side = Side(file, file.new, (), {}, self.scopes, (), False)
        for number in sorted(file.new):
            scope = self.scopes.owner.get(number)
            self.text[scope] = self.text.get(scope, "") + file.new[number] + "\n"
            if asserts(file.new[number], file.suffix):
                for claim in claims(statement(file.new, number)[0], file.suffix):
                    claim.number, claim.header = number, scope
                    self.names.setdefault(scope, set()).update(side.names(claim) - called(claim.expected))


def decorated(file, number):
    """The line of the test below a decorator."""
    return next((below for below in range(number + 1, number + 12) if re.match(r"\s*(async\s+)?def\s", file.new.get(below, ""))), None)
