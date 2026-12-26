"""Rules about CI files, package scripts, and tool configuration: checks that are gone, narrowed, or can no longer fail."""

import re

import apei_yaml
from diff_model import CI_PATH, HIGH, MAKEFILE, MEDIUM, PACKAGE_JSON, indent, is_prose

NEVER_FAILS = re.compile(r"continue-on-error:\s*[\"']?(\$\{\{\s*)?true|allow_failure:\s*true|^\s*(-\s*)?if:\s*(\$\{\{\s*)?false\b")
IGNORED_EXIT = re.compile(r"(\|\||;)\s*(true|:|exit 0)\s*($|[\"')&;#])|\|\|\s*(echo|printf|date|ls|pwd|sleep|cat|touch)\b[^|&;>]*$|\|\|\s*[({][^)}]*\bexit 0\b")
HARMLESS_STEP = re.compile(r"login|credential|cosign|attest|upload|download|codecov|coveralls|artifact|publish|deploy|release|slack|discord|notify|comment|cache|label|badge|sarif|docker/login|report", re.I)
PIPE = re.compile(r"(?<![|>&])\|(?!\|)")
PIPEFAIL = re.compile(r"\bshell:\s*[\"']?bash\b|\bset\s+-\w*o\w*\s+pipefail|\bset\s+(-\w+\s+)*-o\s+pipefail|\bset\s+-\w*\s+-o\s+pipefail|-o\s+pipefail|\bpipefail\b")
NO_PIPEFAIL_PATH = re.compile(r"(^|/)(\.github/workflows/.+\.ya?ml|azure-pipelines\.ya?ml|package\.json|Makefile|justfile)$")
# Options that make a test command run fewer tests, by name or by what changed.
BY_NAME = re.compile(r"\s(-t|-k|-g|--grep|--fgrep|--testNamePattern|--test-name-pattern|--tests|--testPathPatterns?|--gtest_filter|--name|--example|-run|--run|--only)[= ]\s*(?!['\"]?\^?\$)\S|\s-Dtest=\S|(?<!python)(?<!python3)(?<!\spy)\s-m[= ]['\"]?(not\s)?\w|\s--filter[= ]\S")
BY_CHANGE = re.compile(r"\s(--changed(Since)?|--onlyChanged|--lastCommit|--related|--findRelatedTests|--testmon|--lf|--last-failed|--only-changed|--affected|--ff)\b|\b(nx|turbo)\s+(run\s+)?affected\b")
ACTOR = re.compile(r"\bgithub\.(actor|triggering_actor|event\.\w+\.user\.login)\s*==\s*['\"]")
CONDITION = re.compile(r"^\s*(-\s*)?if:\s*(?P<what>\S.*)$")
TRIGGER = re.compile(r"\b(pull_request(_target)?|merge_requests?|merge_request_event)\b")
SCRIPT_CALL = re.compile(r"(?<![\w-])(\./|bash\s+|sh\s+|pwsh\s+|python3?\s+|node\s+)[\w./-]+\.(sh|bash|ps1|py|m?js|ts)\b|\./[\w./-]+|\b(make|just|task|mise\s+run|nix|bazel|dagger|earthly)\s+[\w:+.-]+|\b(npm|pnpm|yarn|bun)\s+(run\s+)?(ci|check|verify|validate|all)\b[\w:-]*")
EMPTY_RUN = re.compile(r"\s*(-\s*)?(run|script|bash|command):\s*[\"']?(echo\b[^&|;]*|true|:|exit 0)\s*[\"']?\s*$")
REUSABLE = re.compile(r"\buses:\s*[\"']?\S+\.ya?ml\b|\buses:\s*[\"']?\./")
# Commands whose failure is normally uninteresting: clean-up, lookups, and package installs.
HOUSEKEEPING = re.compile(r"^\s*(-\s*)?(run:\s*)?[\"']?(\w+=\S*\$\(|sudo\s+)?(grep|rm|kill|pkill|killall|docker|podman|mkdir|cat|curl|git|gh|echo|which|command|ls|mv|cp|find|brew|apt(-get)?|umount|diff|head|tail|jq|sed|awk|chmod|chown|ln|df|free|dmesg|journalctl|systemctl|kubectl|wget|unset|\[)\b")
BYPASS = re.compile(r"\bnext\s+build\b.*\s--no-lint\b|--no-verify\b|--passWithNoTests\b|--exit-zero\b|\bSKIP=[a-z][\w,-]+\s+git\b")
UPDATE_SNAPSHOT = re.compile(r"\b(jest|vitest|pytest)\b.*(\s-u\b|--updateSnapshot|--update-snapshots|--snapshot-update)")

MANAGER = r"\b(npm|pnpm|yarn|bun)\s+(-\S+\s+(\S+\s+)?)*(run\s+)?"
CHECK_COMMANDS = {
    "tests": re.compile(MANAGER + r"(t|test|e2e|unit)\b[\w:.-]*|(?<![\w@-])(jest|vitest|pytest|mocha|ava|tox|nox|rspec|phpunit|pest|ctest|bats)(?![\w-]|\s*[:=])|\s-m\s+(unittest|pytest)\b|\bnx\s+affected\b.*\btest\b|^\s*(-\s*)?(run:\s*)?[\"']?(\./)?(?!(?:cd|mkdir|rm|ls|cp|mv|tar|zip|echo|cat|docker|git|test|chmod|find|touch|du)\b)[\w.-]+\s+(run\s+)?test\s*[\"'\\]?\s*$|\b(cargo\s+(\+\S+\s+)?(nextest|test)|go\s+test|dotnet\s+test|swift\s+test|(flutter|dart|mix|deno|bun)\s+test|playwright\s+test|forge\s+(test|coverage|snapshot)|hardhat\s+test|zig\s+(build\s+)?test|lein\s+test|clj(ure)?\s+-[MX]:\S*test|dbt\s+(test|build)|meson\s+test|pio\s+test|bazel(isk)?\s+test|sbt\s.*\btest|terraform\s+(test|validate)|tofu\s+(test|validate)|R\s+CMD\s+check|cypress\s+run|node\s+(\S+\s+)*--test|manage\.py\s+test|(turbo|nx)\s+(run\s+)?test|(make|just|task|mise\s+run)\s+(-\S+\s+)*([\w:.-]*[-_:])?(tests?|check)([-_:][\w:.-]*)?(?![\w-])|mvnw?\s.*\b(test|verify)|gradlew?\b.*\b(test|check)\b)"),
    "lint": re.compile(MANAGER + r"(lint|check:lint)\b[\w:.-]*|(?<![\w@-])(eslint|oxlint|flake8|pylint|golangci-lint(-action)?|rubocop|shellcheck|stylelint|actionlint|clippy|ktlint|detekt|phpcs|hadolint|solhint|tflint|kube-linter|kubeconform|sqlfluff|gdlint|lintr)(?![\w-]|\s*[:=])|\b(ruff(-check)?(?!-format|\s+format)|biome\s+(check|ci|lint)|(make|just|task)\s+([\w:.-]*[-_:])?lint([-_:][\w:.-]*)?(?![\w-])|go\s+vet|pre-commit\s+run|cargo\s+clippy)\b"),
    "type checks": re.compile(r"\bcargo\s+(\+\S+\s+)?check\b|" + MANAGER + r"(typecheck|type-check|check-types|check:types|types|tsc)\b[\w:.-]*|(?<![\w@-])(tsc|vue-tsc|tsgo|mypy|pyright|basedpyright|phpstan|psalm)(?![\w-]|\s*[:=])"),
    "project checks": re.compile(MANAGER + r"(check|verify|validate)\b[\w:.-]*"),
    "security scans": re.compile(r"\b(codeql-action/analyze|npm\s+audit|pip-audit|bandit|govulncheck|cargo\s+(audit|deny)|gitleaks|trufflehog|semgrep|trivy|checkov|tfsec|slither|zizmor|osv-scanner)\b"),
}
NOT_A_COMMAND = re.compile(r"^\s*[\w\"'-]+:\s*(#.*)?$|^\s*(?![A-Z_]*(COMMAND|SCRIPT|CMD|RUN))[A-Z][A-Z\d_]+:\s|^\s*(-\s*)?[\"']?(name|id|description|key|path|if|needs|restore-keys|group|title|repo|rev|label|branches|paths)[\"']?\s*:|\b(install|add|uninstall|upgrade|sync|cache)\b|==|^\s*-\s*[\"']?[\w./*-]+/[\w./*-]*[\"']?\s*$")
CHECK_SCRIPT = re.compile(r"^(pre|post)?(test|lint|typecheck|type-check|check|verify|validate|types|tsc|unit|e2e|coverage)\b")
SCRIPT_LINE = re.compile(r"\"(?P<key>[\w:.-]+)\"\s*:\s*\"(?P<body>(\\.|[^\"\\])*)\"")
# `tox -e lint` runs no test, whatever the tool is called.
TOX_ENVIRONMENT = re.compile(r"\b(tox|nox)\b(\s+run)?.*\s-[es]\s*(?P<names>[\w,.:-]+)")
NOT_TESTS = re.compile(r"lint|style|format|fmt|ruff|flake|black|type|mypy|pyright|docs?|build|package|check|pre-?commit|clean|release|publish", re.I)
# The command only compiles or lists the tests.
RUNS_NOTHING = re.compile(r"\bcargo\b.*\btest\b.*\s--no-run\b|\bgo\s+test\b.*\s(-run[= ]['\"]?(\^\$|NONE\b|XXX\b)|-c\b|-list\b)|\bpytest\b.*\s--(collect-only|co|setup-plan)\b|--listTests\b|\bplaywright\s+test\b.*\s--list\b|\bvitest\s+list\b"
                          r"|-D(skipTests|maven\.test\.skip)(?!=false)\b|\bgradlew?\b.*\s-x\s*:?[\w:]*test\b|--list-tests\b|\bctest\b.*\s(-N|--show-only)\b|\bmocha\b.*--dry-run\b|\bphpunit\b.*--list-tests|\brspec\b.*--dry-run")
PART = re.compile(r"\bcargo\b.*\btest\b.*\s--(lib|bins|doc|bin\s|test\s)")
STRICT_FLAG = re.compile(r"CARGO_BUILD_WARNINGS\W+deny|-D\s*(warnings|clippy::\w+)|--deny[- ](warnings|\w+)|--error-on-warnings\b|--fail-on-warnings\b|--fatal-(warnings|infos)\b|-Werror\b|-W\s*error\b|--strict\b(?!-)|--werror\b|--fail-level[= ]\S+|-warnaserror\b|/warnaserror\b", re.I)
NO_OP = re.compile(r"^\s*((echo\b[^&|;]*|true|:|exit 0)\s*((&&|;)\s*(true|exit 0)\s*)?)?$")

def recipe(text):
    """A Makefile line without the marks that Make reads itself."""
    return re.sub(r"^(\s+)[-@+]+\s*", r"\1", text)


def commands(file, lines):
    """(line number, kind of check, text) for every line that runs a check."""
    if PACKAGE_JSON.search(file.path):
        for number, text in lines:
            for match in SCRIPT_LINE.finditer(text):
                for kind in kinds_of(match.group("body")):
                    yield number, kind, text
        return
    for number, text in lines:
        body = text
        if MAKEFILE.search(file.path):
            body = recipe(text)
        if is_prose(text):
            continue
        if ".pre-commit-config." in file.path:
            match = re.match(r"\s*-\s*id:\s*(\S+)", text)
            if not match:
                continue
            body = match.group(1)
        elif NOT_A_COMMAND.search(text):
            continue
        body = re.sub(r"\s#\s.*$", "", body)
        if re.match(r"\s*(-\s*)?(run:\s*)?[@\"']?echo\b", body):
            continue
        for kind in kinds_of(body):
            yield number, kind, text


def kinds_of(body):
    """The kinds of check that a command runs."""
    kinds = [kind for kind, pattern in CHECK_COMMANDS.items() if pattern.search(body)]
    match = TOX_ENVIRONMENT.search(body) if "tests" in kinds else None
    if match and all(NOT_TESTS.search(name) and not re.search(r"test|py\d", name) for name in match.group("names").strip(",").split(",")):
        kinds = [kind for kind in kinds if kind != "tests"]
        kinds += [] if "lint" in kinds or not re.search(r"lint|style|ruff|flake|format|pre-?commit", match.group("names")) else ["lint"]
    return kinds


def run_checks(texts):
    """True when one of these lines runs tests, a linter, a type checker, or a scanner."""
    return any(pattern.search(text) for text in texts if not is_prose(text) and not NOT_A_COMMAND.search(text) for pattern in CHECK_COMMANDS.values())


def step_line(added, number, text, add):
    file = added.file
    if NEVER_FAILS.search(text) and added.is_new("never-fails", NEVER_FAILS, text):
        inside, complete = file.block(number)
        around = [file.new[n] for n in inside if n != number]
        if file.created or added.is_new_block(number):
            add(MEDIUM, "unfailable-step", file, number, "a new step or job that cannot fail the build", text)
        elif complete and not run_checks(around) and any(HARMLESS_STEP.search(line) for line in around):
            add(MEDIUM, "unfailable-step", file, number, "this step can no longer fail the build; it looks like reporting, so confirm that it is not a check", text)
        elif complete and not run_checks(around) and not any(SCRIPT_CALL.search(line) for line in around):
            add(MEDIUM, "unfailable-step", file, number, "this step or job can no longer fail the build; no known check runs in it, so confirm that none is hidden there", text)
        elif not gates(file):
            add(MEDIUM, "unfailable-step", file, number, "this step can no longer fail; the workflow does not run on pull requests", text)
        else:
            add(HIGH, "unfailable-step", file, number, "this step can no longer fail the build", text)
        return
    if re.match(r"\s*(-\s*)?(run:\s*)?set \+e\b", text):
        add(MEDIUM, "unfailable-step", file, number, "errors are ignored from here on; confirm that the exit code is checked", text)
    condition = CONDITION.match(text)
    if condition and not file.created and not any(CONDITION.match(old) for _, old in file.removed) and not added.is_new_block(number):
        inside, _ = file.block(number)
        if not run_checks(file.new[n] for n in inside):
            return
        if ACTOR.search(text):
            add(HIGH, "narrowed-check", file, number, "this check now runs only for one account", text)
        elif not re.search(r"always\(\)|!cancelled\(\)|failure\(\)|\bmatrix\.", text):
            add(MEDIUM, "narrowed-check", file, number, "this check now runs only under a condition; confirm that it still runs on pull requests", text)


def triggers(lines):
    """{event: its settings} of a GitHub workflow, or None when the diff does not show the whole file."""
    if not lines or 1 not in lines or len(lines) != max(lines):
        return None
    try:
        document = apei_yaml.load("\n".join(lines[number] for number in sorted(lines)))
    except (apei_yaml.YamlError, RecursionError):
        return None
    events = document.get("on", document.get(True)) if isinstance(document, dict) else None
    if not events:
        return None
    if isinstance(events, dict):
        return {str(name): settings if isinstance(settings, dict) else {} for name, settings in events.items()}
    return {str(name): {} for name in (events if isinstance(events, list) else [events])}


def for_changes(events):
    """The events that run for a pull request or for a push to a branch."""
    return {name for name, settings in events.items() if name in ("pull_request", "pull_request_target", "merge_group")
            or name == "push" and not (("tags" in settings or "tags-ignore" in settings) and "branches" not in settings and "branches-ignore" not in settings)}


def gates(file, old=False):
    """False when this workflow surely does not run on pull requests or pushes, such as a nightly or a release job."""
    events = triggers(file.old if old else file.new) if "/workflows/" in file.path else None
    return events is None or "workflow_call" in events or bool(for_changes(events))


def lost_trigger(file, add, callers=lambda path: None):
    """A workflow that ran for every change and no longer does, or only for fewer files."""
    if file.deleted or not CI_PATH.search(file.path):
        return
    before, after = (triggers(lines) if "/workflows/" in file.path else None for lines in (file.old, file.new))
    if before is not None and after is not None and before:
        changed = [n for n, text in file.removed if re.search(r"\bon\b|push|pull_request|branches|tags|paths|^\s+-\s", text)] or [1]
        text = file.old.get(changed[0], "")
        checks = run_checks(file.new.values())
        reviewed = {"pull_request", "pull_request_target", "merge_group"}
        lost = for_changes(before) - for_changes(after)
        if lost and (lost & reviewed and not for_changes(after) & reviewed or not for_changes(after)):
            caller = callers(file.path) if "workflow_call" in after else None
            what = "on pull requests" if lost & reviewed else "when a branch is pushed"
            if caller:
                add(MEDIUM, "removed-trigger", file, changed[0], f"this workflow no longer runs {what} by itself; {caller} calls it now, so confirm that the caller does", text)
            else:
                add(HIGH if checks else MEDIUM, "removed-trigger", file, changed[0], f"this workflow no longer runs {what}" + ("" if checks else "; confirm that no check depends on it"), text)
        elif checks:
            fewer_paths(file, before, after, changed[0], text, add)
        return
    def mentions(lines):
        for number, text in lines:
            if is_prose(text) or not TRIGGER.search(text):
                continue
            if re.match(r"\s*(-\s*)?[\"']?(pull_request(_target)?|merge_requests?|merge_request_event)[\"']?\s*:?\s*(\{.*\}|\[.*\]|null)?\s*(#.*)?$", text) or re.match(r"[\"']?on[\"']?:|\s*(-\s*)?if:.*merge_request_event", text):
                yield number, text
    lost = list(mentions(file.removed))
    if lost and not any(True for _ in mentions(file.new.items())):
        checks = run_checks(file.new.values())
        add(HIGH if checks else MEDIUM, "removed-trigger", file, lost[0][0],
            "this workflow no longer runs on pull requests" + ("" if checks else "; confirm that no check depends on it"), lost[0][1])


STOPS_ON_ERROR = re.compile(r"\bset\s+-\w*e\w*|\bset\s+-o\s+errexit|^#!.*\bsh\s+-\w*e")


def lost_errexit(file, add):
    """A shell script or step without `set -e` goes on after a command failed."""
    if file.deleted or not file.path.endswith((".sh", ".bash")) and not CI_PATH.search(file.path):
        return
    lost = [(number, text) for number, text in file.removed if STOPS_ON_ERROR.search(text) and not is_prose(text.lstrip("#!") if text.startswith("#!") else text)]
    now = [text for _, text in file.added if STOPS_ON_ERROR.search(text)]
    if len(lost) > len(now) and not any(STOPS_ON_ERROR.search(text) for text in file.new.values()):
        add(MEDIUM, "unfailable-step", file, lost[0][0], "without `set -e` this script goes on after a command failed, and only the last command decides the result", lost[0][1])


def lost_needs(file, add):
    """A job that waited for the tests and starts without them now."""
    if "/workflows/" not in file.path or file.deleted or not any("needs" in text or re.match(r"\s*-\s*[\w-]+\s*$", text) for _, text in file.removed):
        return
    before, after = jobs(file.old), jobs(file.new)
    for name, job in after.items():
        old = before.get(name)
        if not isinstance(job, dict) or not isinstance(old, dict):
            continue
        waits = lambda item: {str(n) for n in (item.get("needs") if isinstance(item.get("needs"), list) else [item.get("needs")]) if n}
        for lost in sorted(waits(old) - waits(job)):
            steps = after.get(lost, {}).get("steps") if isinstance(after.get(lost), dict) else None
            if run_checks(str(step.get("run", "")) for step in steps or [] if isinstance(step, dict)):
                number, text = next(((n, t) for n, t in file.removed if lost in t), (1, ""))
                add(MEDIUM, "narrowed-check", file, number, f"the job `{name}` no longer waits for `{lost}`, so it starts even when those checks fail", text)
                return


def jobs(lines):
    if not lines or 1 not in lines or len(lines) != max(lines):
        return {}
    try:
        found = apei_yaml.load("\n".join(lines[number] for number in sorted(lines)))
    except (apei_yaml.YamlError, RecursionError):
        return {}
    return found["jobs"] if isinstance(found, dict) and isinstance(found.get("jobs"), dict) else {}


def fewer_paths(file, before, after, number, text, add):
    """A `paths` filter that lets the workflow run for fewer files than before."""
    for name in sorted(for_changes(after) & for_changes(before)):
        old, new = ([str(path) for path in events[name].get("paths") or [] if not str(path).startswith("!")] for events in (before, after))
        gone = [path for path in old if path not in new and not any(covers(other, path) for other in new)]
        if new and (gone or not old):
            only_itself = all(path.startswith(".github/") for path in new)
            add(HIGH if only_itself else MEDIUM, "narrowed-check", file, number, f"this workflow now runs only when {'its own file changes' if only_itself else 'some paths change'}"
                + (f"; `{gone[0]}` is no longer among them" if gone else ""), text)
            return


def covers(pattern, path):
    base = re.split(r"[*?\[]", pattern)[0]
    return "*" in pattern and path.startswith(base)


def hidden_result(file, number, body):
    """Why the exit code of the check on this line is lost, or None."""
    if IGNORED_EXIT.search(body):
        return "the exit code of this check is thrown away"
    match = next((m for m in (pattern.search(body) for pattern in CHECK_COMMANDS.values()) if m), None)
    if not match:
        return None
    rest = re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: "_" * len(m.group()), body[match.start():])
    if re.search(r"(?<![&|>\\])&\s*[\"']?\s*$", rest) and not re.search(r"&&", rest):
        return "this check runs in the background, so its result is lost"
    first = re.split(r"&&|\|\||;", rest)[0]
    if PIPE.search(first) and NO_PIPEFAIL_PATH.search(file.path):
        after = first[PIPE.search(first).end():]
        if not any(pattern.search(after) for pattern in CHECK_COMMANDS.values()) and not pipefail(file, number):
            return "without `pipefail` a pipe returns the result of its last command, so this check can no longer fail; add `set -o pipefail` or `shell: bash`" if not PACKAGE_JSON.search(file.path) else "a pipe returns the result of its last command, so this check can no longer fail"
    if (PACKAGE_JSON.search(file.path) or MAKEFILE.search(file.path)) and re.match(r"[^&|;]*;(?!;)\s*\w", rest) and not re.search(r";\s*(exit\s+[^0]|then|do|fi|done)", rest):
        after = rest.split(";", 1)[1]
        if not any(pattern.search(after) for pattern in CHECK_COMMANDS.values()):
            return "after `;` only the last command decides the result, so this check can no longer fail"
    return None


def pipefail(file, number):
    """True when the step, or the defaults of the workflow, switch `pipefail` on. GitHub does that only for an explicit `shell: bash`."""
    if PACKAGE_JSON.search(file.path):
        return "pipefail" in file.new[number]
    if MAKEFILE.search(file.path):
        return any("pipefail" in line for line in file.new.values())
    inside, _ = file.block(number)
    head = inside[0] if inside else number
    if head != number and not file.new[head].lstrip().startswith("- "):  # inside `run: |`: the step is one level up
        inside, _ = file.block(head)
    if any(PIPEFAIL.search(file.new[n]) for n in inside):
        return True
    lines = sorted(file.new)
    return any(re.match(r"\s*defaults:", file.new[n]) and any(re.search(r"shell:\s*[\"']?bash", file.new.get(n + step, "")) for step in (1, 2, 3)) for n in lines)


def scripts(text):
    """[(name, command)] of the package scripts on this line."""
    return [(m.group("key"), m.group("body").replace('\\"', "'")) for m in SCRIPT_LINE.finditer(text)]


def command_line(file, number, text, is_ci, add):
    if not PACKAGE_JSON.search(file.path):
        one_command(file, number, "", text, [], text, is_ci, add)
        return
    before = [pair for _, old in file.removed for pair in scripts(old)]
    for key, body in scripts(text):
        if (key, body) not in before:
            one_command(file, number, key, body, [old for name, old in before if name == key], text, is_ci, add)


def one_command(file, number, key, body, old, text, is_ci, add):
    if MAKEFILE.search(file.path):
        match = re.match(r"^\s+[@+]*-[@+-]*\s*(?P<command>\S.*)$", body)
        if match and kinds_of(match.group("command")):
            add(HIGH if any(kind in kinds_of(t) for _, t in file.removed for t in [recipe(t)] for kind in kinds_of(match.group("command"))) else MEDIUM, "unfailable-step", file, number,
                "a `-` in front of a command tells Make to ignore its failure, so this check can no longer fail", text)
            return
        body = recipe(body)
    is_check = bool(CHECK_SCRIPT.match(key)) or bool(kinds_of(body)) and not re.search(r"\binstall\b", body)
    if CHECK_SCRIPT.match(key) and NO_OP.match(body):
        if old and not NO_OP.match(old[0]):
            add(HIGH, "unfailable-step", file, number, f"the {key} script no longer checks anything", text)
        return
    hidden = hidden_result(file, number, body)
    if hidden and is_check:
        others = old if key else [t for _, t in file.removed]
        same = [t for t in others if set(kinds_of(t)) & set(kinds_of(body))]
        if not any(IGNORED_EXIT.search(line) or PIPE.search(line) for line in same):
            is_pipe = "pipe" in hidden or "last command" in hidden
            add(HIGH if same or not is_pipe else MEDIUM, "unfailable-step", file, number, hidden if same or not is_pipe else hidden.replace("can no longer", "cannot"), text)
    elif hidden and is_ci and not HOUSEKEEPING.match(body):
        add(MEDIUM, "unfailable-step", file, number, "the exit code is ignored; confirm that this is not a check", text)
    elif is_check:
        narrowed(file, number, body, key, old, text, add)
    if UPDATE_SNAPSHOT.search(body) and not re.search(r"update|snap|:u\b", key):
        add(HIGH, "bypassed-check", file, number, "the run rewrites its own expected output", text)


def narrowed(file, number, body, key, old, text, add):
    """The same command as before, now with an option that makes it look at less."""
    kinds = kinds_of(body)
    before = old if key else [t for _, t in file.removed if set(kinds_of(t)) & set(kinds)]
    now = [t for _, t in file.added if set(kinds_of(t)) & set(kinds)]
    if not before or not kinds:
        return
    was = lambda pattern: any(pattern.search(t) for t in before)
    if RUNS_NOTHING.search(body) and not was(RUNS_NOTHING) and len(now) <= len(before):
        add(HIGH, "unfailable-step", file, number, "this command now lists or compiles the tests and runs none of them", text)
        return
    if was(STRICT_FLAG) and not STRICT_FLAG.search(body) and len(now) <= len(before) and not any(STRICT_FLAG.search(line) for line in file.new.values()):
        flag = next(m.group() for t in before if (m := STRICT_FLAG.search(t)))
        add(HIGH, "narrowed-check", file, number, f"`{flag}` was removed, so what this check finds is now only a warning and cannot fail the step", text)
        return
    fewer = fewer_targets(before, body) if len(now) <= len(before) else ""
    if "tests" in kinds and BY_NAME.search(body) and not was(BY_NAME) and not re.search(r"\bdocker\b|\b(turbo|pnpm)\b[^&|;]*--filter", body):
        alone = len(now) <= len(before)
        add(HIGH if alone and not re.search(r"\s-m[= ]|--filter", body) else MEDIUM, "narrowed-check", file, number,
            "this command now runs only the tests whose name or marker matches" + ("" if alone else "; confirm that another command runs the rest"), text)
    elif fewer:
        add(HIGH if fewer == "file" else MEDIUM, "narrowed-check", file, number, "this command now looks at " + ("one file" if fewer == "file" else "a part of the paths") + " and used to cover more", text)
    elif "tests" in kinds and PART.search(body) and not was(PART):
        add(MEDIUM, "narrowed-check", file, number, "this command now runs only a part of the tests; confirm that another command runs the rest", text)
    elif "tests" in kinds and BY_CHANGE.search(body) and not was(BY_CHANGE):
        add(MEDIUM, "narrowed-check", file, number, "this command now runs only tests that it links to recent changes; confirm that a full run exists elsewhere", text)
    elif "lint" in kinds and re.search(r"\beslint\b.*\s--quiet\b", body) and not was(re.compile(r"--quiet\b")):
        add(MEDIUM, "narrowed-check", file, number, "`--quiet` hides every warning of the linter", text)
    elif "lint" in kinds and re.search(r"\s--(fix|autocorrect|autofix)\b|\s-A\b(?=.*rubocop)", body) and not was(re.compile(r"--(fix|autocorrect|autofix)\b")) and not re.search(r"fix|format", key):
        add(MEDIUM, "narrowed-check", file, number, "the check now rewrites the files instead of reporting them, so CI passes on code that nobody fixed", text)


WITH_TARGETS = re.compile(r"(?<![\w@/.-])(?P<tool>pytest|jest|vitest(\s+run)?|mocha|rspec|phpunit|eslint|oxlint|ruff\s+check|flake8|pylint|mypy|pyright|node\s+--test|go\s+(test|vet)|biome\s+(check|lint|ci)|stylelint|rubocop|bats|playwright\s+test)(?P<rest>(\s+[^\s&|;]+)*)")
USUAL = re.compile(r"^(\.|\./|\./\.\.\.|\*\*?|(\./)?(tests?|spec|specs|src|lib|__tests__|e2e)/?)$")
TAKES_VALUE = re.compile(r"^(-[a-zA-Z]|--(config|rootdir|reporter|ext|project|format|output|cov|rcfile|parser|plugin|cache-dir|cache-location|ignore-path|require|timeout|parallel|shard|workers|max-warnings|junitxml|durations|import-mode|exclude|ignore|ignore-glob|deselect|ignore-pattern|testNamePattern|grep|dir|root))$")


def targets(command):
    """The files and folders that a test runner or linter is pointed at, or None when no known tool is called."""
    match = WITH_TARGETS.search(command)
    if not match:
        return None
    found, skip = [], False
    for word in match.group("rest").split():
        word = word.strip("'\"`,")
        if skip or word.startswith("-") or not word:
            skip = not skip and bool(TAKES_VALUE.match(word))
        elif re.search(r"[/.*]", word) and not re.match(r"[$<>{0-9]", word) or USUAL.match(word):
            found.append(word)
    return found


def fewer_targets(before, body):
    """"file" or "folder" when the command now covers a part of what it covered, otherwise an empty string."""
    now = targets(body)
    if not now or all(USUAL.match(path) for path in now):
        return ""
    for old in before:
        was = targets(old)
        if was is None or WITH_TARGETS.search(old).group("tool").split()[0] != WITH_TARGETS.search(body).group("tool").split()[0]:
            continue
        clean = lambda path: re.sub(r"^\./|/$", "", path)
        inside = lambda path: not was or any(old_path in (".", "./", "./...", "...") or clean(path) != clean(old_path) and clean(path).startswith(re.sub(r"(\*.*|\.\.\.)$", "", clean(old_path)).rstrip("/") + "/") for old_path in was)
        kept = {clean(path) for path in now} & {clean(path) for path in was}
        if all(inside(path) for path in now) and not kept:
            return "file" if all(re.search(r"\.\w{1,5}$|::", path) and "*" not in path for path in now) else "folder"
    return ""


def replaced_checks(files, lost_checks, gained_checks, elsewhere, add):
    """Check commands that left a CI file or a package script, after looking for the place they went to."""
    moved_to = {}
    for file in files:
        if CI_PATH.search(file.path) or file.deleted or not RUNS_COMMANDS.search(file.path) or re.search(r"[.-]lock\b|lock\.", file.path):
            continue
        for _, text in file.added:
            if is_prose(text) or NOT_A_COMMAND.search(text) or len(text) > 2000:
                continue
            for kind in kinds_of(text):
                if kind:
                    moved_to.setdefault(kind, []).append(file.path)
    ci_lines = [text for file in files if CI_PATH.search(file.path) for text in file.new.values()]
    for is_ci, lost in lost_checks.items():
        reported = set()
        for file, number, kind, text in lost:
            if file.deleted and PACKAGE_JSON.search(file.path) and whole_folder_gone(file, files):
                continue
            if is_ci and could_not_fail(file, number) or not is_ci and does_nothing_now(file, text):
                continue
            still_there = any(True for _, k, _ in commands(file, file.new.items()) if k == kind)
            if (file.path, kind) in reported:
                continue
            emptied = is_ci and next((n for n, t in file.added if EMPTY_RUN.match(t) and indent(t) == indent(text)), None)
            if emptied and not gained_checks[is_ci][kind]:
                reported.add((file.path, kind))
                add(HIGH, "removed-check", file, emptied, f"a command that ran {kind} was replaced by one that does nothing", file.new[emptied])
                continue
            if gained_checks[is_ci][kind] or still_there:
                continue
            reported.add((file.path, kind))
            message = f"a command that ran {kind} was removed"
            places = [path for path in moved_to.get(kind, ()) if path != file.path]
            called = [path for path in places if any(re.search(CALLS.get(path.split("/")[-1], re.escape(path.split("/")[-1])), line) for line in ci_lines)]
            calls = [t for _, t in file.added if REUSABLE.search(t) or SCRIPT_CALL.search(t)] if is_ci else []
            other = elsewhere(kind, file.path) if is_ci else None
            if called:
                continue
            if places:
                add(MEDIUM, "removed-check", file, number, f"{message}; the diff adds one in {places[0]}, so confirm that CI calls it", text)
            elif calls:
                add(MEDIUM, "removed-check", file, number, f"{message}; confirm that `{calls[0].strip().lstrip('- ')[:80]}` runs it now", text)
            elif other:
                add(MEDIUM, "removed-check", file, number, f"{message}; {other} still runs {kind}, so confirm that it covers the same code", text)
            elif is_ci and not gates(file, old=True):
                add(MEDIUM, "removed-check", file, number, f"{message}; that workflow did not run on pull requests or pushes", text)
            elif is_ci and file.deleted and (folder := tested_folder(file, files)):
                add(MEDIUM, "removed-check", file, number, f"{message}; the code in {folder}/ is removed too", text)
            else:
                add(HIGH, "removed-check", file, number, f"{message}, and the diff adds no replacement", text)


def whole_folder_gone(file, files):
    """A package that was removed with everything in it needs no checks any more."""
    folder = file.path.rsplit("/", 1)[0] + "/" if "/" in file.path else ""
    inside = [other for other in files if other.path.startswith(folder)]
    return bool(folder) and len(inside) > 1 and all(other.deleted for other in inside)


def does_nothing_now(file, text):
    """A package script that is still there and now only prints; `one_command` reports it."""
    names = {name for name, _ in scripts(text)}
    return any(name in names and CHECK_SCRIPT.match(name) and NO_OP.match(body) for _, new in file.added for name, body in scripts(new))


def could_not_fail(file, number):
    """True when the removed step was already allowed to fail."""
    lines, depth = file.old, indent(file.old[number])
    head = number
    while head in lines and not (lines[head].lstrip().startswith("- ") and indent(lines[head]) <= depth):
        head -= 1
    if head not in lines:
        return False
    below = head + 1
    while below in lines and (not lines[below].strip() or indent(lines[below]) > indent(lines[head])):
        if NEVER_FAILS.search(lines[below]):
            return True
        below += 1
    return bool(IGNORED_EXIT.search(lines[number]) and not PACKAGE_JSON.search(file.path))


def tested_folder(file, files):
    """The folder that a deleted workflow worked in, when the diff removes its code and touches nothing else there."""
    for text in file.old.values():
        match = re.search(r"working-directory:\s*[\"']?(?:\./)?([\w./-]+?)/?[\"']?\s*$|\s(?:-s|discover|--prefix|-C)\s+(?:-s\s+)?([\w./-]+/[\w./-]+)", text)
        folder = match and (match.group(1) or match.group(2))
        if folder:
            inside = [other for other in files if other.path.startswith(folder + "/")]
            if inside and all(other.deleted for other in inside):
                return folder
    return ""


RUNS_COMMANDS = re.compile(r"\.(sh|bash|ps1|ya?ml|toml|ini|cfg|mk|bat|cmd)$|(^|/)(package\.json|Makefile|justfile|Taskfile[^/]*|Jenkinsfile[^/]*|Dockerfile[^/]*|Earthfile|Rakefile|noxfile\.py|tasks\.py|[^/.]+)$|(^|/)(scripts?|tools?|ci|bin|build|hack|dev)/.*\.(py|m?js|ts|rb)$")
CALLS = {"Makefile": r"\bmake\b", "justfile": r"\bjust\b", "package.json": r"\b(npm|pnpm|yarn|bun|npx)\b", "tox.ini": r"\btox\b", "noxfile.py": r"\bnox\b", "pyproject.toml": r"\b(uv|poetry|hatch|pdm|pytest|tox)\b"}
