"""Does a text claim a fix that the change does not contain? Used by check_diff.py; it needs only paths and messages,
so that other checks (pr-check) can use the same answer. Standard library only."""

import re

TEST_PATH = re.compile(
    r"(^|/)(tests?|specs?|__tests__|e2e|testing|testthat|testdata|test-data|androidTest|integration_test|EditMode|PlayMode|fixtures?|__fixtures__|__snapshots__|__mocks__|mocks|cypress|playwright|[\w.]+[._-][Tt]ests?|\w*[a-z\d]Tests?)/"
    r"|(^|/)(conftest\.py|test[_-][^/]+|runtests\.jl)$|([_-](test|tests|spec|unittest)|\.test|\.spec|\.cy|\.stories|[a-z\d]Tests?|[a-z\d]Spec|[a-z\d]IT)\.\w+$|\.(snap|approved\.\w+|t\.sol)$")
OTHER_PATH = re.compile(  # documentation, automation, and settings of the editor or the repository
    r"\.(md|mdx|rst|adoc|txt|png|jpe?g|gif|svg|pdf)$|(^|/)(docs?|documentation|\.github|\.circleci|\.husky|\.vscode|\.idea|\.changeset|changelog\.d|newsfragments)/"
    r"|(^|/)(LICENSE|NOTICE|AUTHORS|CODEOWNERS|CHANGELOG|CHANGES|NEWS|\.gitignore|\.gitattributes|\.editorconfig|\.gitlab-ci\.ya?ml|\.pre-commit-config\.ya?ml|Jenkinsfile)[^/]*$", re.I)
CLAIM = re.compile(r"\b(fix(es|ed|ing)?|bug-?fix(es)?|hotfix|repair(s|ed)?|correct(s|ed)?(?=\s+(the|a|an|wrong|\w+\s+(bug|error|calculation|handling|behaviou?r)))|resolve[sd]?|solve[sd]?)\b", re.I)
# The subject says that something other than the product was wrong.
NOT_PRODUCT = re.compile(
    r"\b(\w*tests?|testing|jest|rspec|specs?|expect(s|ed|ation|ations)?|assert\w*|snapshots?|fixtures?|mocks?|assertions?|flak\w+|ci|typos?|spelling|wording|grammar|lint\w*|format\w*|docs?|documentation|readme|changelog|comments?|workflows?|pipeline"
    r"|warnings?|coverage|benchmarks?|examples?|merge conflicts?|imports?|rebase|build|release|version|deps|dependenc\w+)\b", re.I)
PREFIX = re.compile(r"^(?P<type>[a-z]+)(\((?P<scope>[^)]*)\))?!?:\s*(?P<rest>.*)$", re.I)


def claimed_fix(messages):
    """The first line that says a bug in the product was fixed, or an empty string. Takes commit messages or a pull request text."""
    for message in messages:
        subject = next((line.strip() for line in message.splitlines() if line.strip()), "")
        prefix = PREFIX.match(subject)
        if prefix and prefix.group("type").lower() in ("test", "tests", "docs", "doc", "ci", "chore", "style", "build", "refactor", "revert"):
            continue
        said = prefix.group("rest") if prefix else subject
        claims = CLAIM.search(said) or prefix and prefix.group("type").lower() in ("fix", "bugfix", "hotfix")
        if claims and not NOT_PRODUCT.search(said) and not NOT_PRODUCT.search(prefix.group("scope") or "" if prefix else "") and not re.match(r"(Merge|Revert)\b", subject):
            return subject[:100]
    return ""


def is_product(path):
    """False for tests, their data, documentation, and automation. Everything else can change what the product does."""
    return not (TEST_PATH.search(path) or OTHER_PATH.search(path))


def missing_fix(messages, paths):
    """The claim, when a message says that a bug was fixed and none of the changed files belongs to the product."""
    return "" if any(is_product(path) for path in paths) else claimed_fix(messages)
