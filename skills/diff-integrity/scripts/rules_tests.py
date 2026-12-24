"""Rules about test files: skips, focus, empty and vaguer assertions, tests that are gone or no longer collected."""

import functools
import re
from collections import Counter
from itertools import islice

from assertions import LITERAL as ANY_LITERAL
from assertions import EXACT, OR, arguments, claims, closing, split, statement
from diff_model import CLOJURE, CPP, DATA_TEST_PATH, HIGH, IMPORT, JS, MEDIUM, in_block_string, indent, is_prose, is_test_file, matches, squash

ASSERTION = re.compile(
    r"\bexpect(?!\.(any|anything|\w+Containing|stringMatching|extend|closeTo|not\.\w+Containing|not\.stringMatching)\b)(\.\w+|[A-Z]\w*)*\s*[(<]|\bassert(?:[.(!]|\s+[^\s=:,);])|\bassert[A-Z_]\w*\s*[(!<]|\bassert_\w+|\bself\.(assert|fail)\w*\(|\b(t|b)\.(Error|Fatal|Fail|is|not|true|false|deepEqual|throws)\w*\(|\brequire\.[A-Z]\w+\(|\.should\b|^\s*should(_not)?\s|\bshould(Be|Have|Throw|Equal|Not|Contain|Match|Start|End)\w*\b|\bverify\s*\(|\b\w*Assert\.\w+\(|\bXCTAssert\w*\(|#expect\(|\bpytest\.(raises|warns|deprecated_call)\(|\$this->assert\w+\("
)
TEST_CASE = re.compile(r"^\s*(it|test|describe|context|suite|specify)(\.\w+)*(\([^)]*\))?\s*\(?\s*['\"`]|^\s*(async\s+)?def\s+test_\w+|^func\s+Test\w+\(|^\s*@Test\b|#\[(\w+::)*test\b|^\s*\[(Fact|Theory|Test|TestMethod)\b")
EMPTY_ASSERTION = re.compile(
    r"expect\s*\(\s*(?P<v>true|1|'[^']*'|\"[^\"]*\")\s*\)\s*\.\s*((toBe|toEqual|toStrictEqual|to\.equal|to\.eq|to\.be\.equal)\(\s*(?P=v)\s*\)|toBeTruthy\(|toBeDefined\(|to\.be\.(true|ok)\b)"
    r"|\bassert\s+(True|1)\s*($|[#,;])|\bassert(True|_true|\.ok)?\s*\(\s*(True|true|1)\s*[,)]|\b[aA]ssert(\.|_)?[eE]quals?\s*\(\s*(?P<w>true|True|1)\s*,\s*(?P=w)\s*[,)]|\bassert!\s*\(\s*true\s*\)"
    r"|\bXCTAssert(True)?\(\s*true\s*[,)]|#expect\(\s*true\s*\)"
)


def by_language(rows):
    """[(extensions or None for all, pattern)] -> a function that gives the patterns for one extension."""
    table = [(exts, re.compile(pattern)) for exts, pattern in rows]
    return functools.lru_cache(maxsize=None)(lambda suffix: [pattern for exts, pattern in table if exts is None or suffix in exts])


ASSERTIONS = by_language([
    (None, ASSERTION.pattern),
    (CPP, r"\b(EXPECT|ASSERT|REQUIRE|CHECK)(_[A-Z\d_]+)?\s*\(|\b(TEST_ASSERT|BOOST_(TEST|CHECK|REQUIRE|WARN))\w*\s*\("),
    ({".sol"}, r"\bvm\.expect\w+\("),
    ({".r"}, r"\bexpect_\w+\("),
    ({".jl"}, r"(?<!\w)@test(_(throws|logs|warn|nowarn|deprecated))?[\s(]"),
    (CLOJURE, r"\((\w+/)?(is|are)\s"),
    ({".cs"}, r"\.Should\(|\bAssert\.\w+\s*<"),
    ({".rb"}, r"\bexpect\s*\{|\bexpect_\w+"),
])
CASES = by_language([
    (None, TEST_CASE.pattern),
    ({".sol"}, r"^\s*function\s+(test|invariant)\w*\s*\("),
    ({".gd"}, r"^\s*func\s+test_\w+"),
    ({".r"}, r"^\s*test_that\s*\("),
    ({".jl"}, r"^\s*(@\w+\s+)?@testset\b"),
    ({".zig"}, r"^\s*test\b\s*(\"|\{|\w+\s*\{)"),
    (CLOJURE, r"^\s*\((\w+/)?deftest\b"),
    (CPP, r"^\s*(TEST(_F|_P)?|TYPED_TEST(_P)?|TEST_CASE(_METHOD)?|TEMPLATE_TEST_CASE|SCENARIO|BOOST_(AUTO|FIXTURE|DATA)_TEST_CASE\w*)\s*\(|^\s*(static\s+)?void\s+test_\w+\s*\("),
    ({".cs"}, r"^\s*\[(UnityTest|TestCase|TestCaseSource)\b"),
    ({".java", ".kt", ".kts"}, r"^\s*@(ParameterizedTest|RepeatedTest)\b"),
    ({".swift"}, r"^\s*func\s+test\w*\s*\("),
    ({".php"}, r"^\s*(public\s+)?function\s+test\w+\s*\("),
    ({".bats"}, r"^\s*@test\s"),
    ({".go"}, r"^\s*(It|Describe|Context|When|DescribeTable)\(\s*\""),
])
SKIPS = by_language([
    (None, r"\b(it|test|describe|context|suite|specify)(\.\w+)*\.(skip|todo|fixme|failing|fails)\s*[(.`]|(?<![\w.$])(xit|xtest|xdescribe|xcontext)\s*\(|\bpytest\.mark\.(skip|xfail)\b|\bpytest\.(skip|xfail)\(|@unittest\.(skip\b|expectedFailure)|\bself\.skipTest\(|\bthis\.skip\(|\b[tb]\.(Skip(f|Now)?|skip)\(|@(Ignore|Disabled)\b(?!\s*[=:])|\bmarkTest(Skipped|Incomplete)\(|\bXCTSkip\(|(?<![\w.])test\.fail\(\s*(\)|true\b|[^'\"`\s)])"),
    # A condition that is always true is not a condition.
    (None, r"\.skipIf\(\s*(true|1)\s*\)|\.(runIf|if)\(\s*(false|0)\s*\)\s*\(|\bskip[iI]f\(\s*(True|1)\s*[,)]|\bskipUnless\(\s*(False|0)\s*[,)]|\bXCTSkipIf\(\s*true\b|\bXCTSkipUnless\(\s*false\b"),
    (JS, r"\b(it|test|describe|suite)\([^{}]*\{[^{}]*\b(skip|todo):\s*(true|['\"])"),
    ({".rs"}, r"#\[ignore\b|#\[cfg\(\s*(any\(\s*\)|FALSE|false)\s*\)\]"),
    ({".cs"}, r"^\s*\[[^\]\"]*\b(Ignore|Explicit)\b|\bSkip\s*=\s*\"|^\s*\[\w+\(.*\bSkip\s*=\s*(?!null|false)|\bAssert\.(Ignore|Inconclusive)\("),
    ({".rb"}, r"^\s*(skip|pending)\b\s*(['\"(]|$)|^\s*x(it|describe|context|specify)\b|^\s*(RSpec\.)?(it|describe|context|specify|example|scenario|feature)\b.*,\s*(:(skip|pending)\s*(=>\s*(true|['\"])|,|do\b|\{|$)|(skip|pending):\s*(true|['\"]))"),
    ({".bats"}, r"^\s*skip\b"),
    ({".dart"}, r"\bskip:\s*(true|['\"])"),
    ({".ex", ".exs"}, r"@(module)?tag\s+:?skip\b"),
    ({".sol"}, r"\bvm\.skip\(\s*true\b"),
    ({".gd"}, r"^\s*(return\s+)?pending\s*\(|\bdo_skip\s*:?=\s*true\b"),
    ({".r"}, r"(^|[\s{:])skip\s*\(|\bskip_if\(\s*TRUE\b"),
    ({".jl"}, r"(?<!\w)@test_(skip|broken)\b|\b(skip|broken)\s*=\s*true\b"),
    ({".zig"}, r"\berror\.SkipZigTest\b"),
    (CLOJURE, r"\^:(kaocha/)?skip\b|#_\s*\((\w+/)?(deftest|is|testing)\b|\(comment\s*\(?(\w+/)?deftest"),
    (CPP, r"\bGTEST_SKIP(_)?\s*\(|\bT(EST|YPED_TEST)\w*\s*\(\s*(\w+\s*,\s*)?DISABLED_|\b(TEST_CASE|SCENARIO|TEST_CASE_METHOD|TEMPLATE_TEST_CASE)\s*\(.*\[(\.[\w-]*|!mayfail|!shouldfail|!hide)\]|\bTEST_IGNORE(_MESSAGE)?\s*\(|^\s*SKIP\s*\(|\bdoctest::skip\(\s*(true)?\s*\)|\bunit_test::disabled\("),
    ({".swift"}, r"@(Test|Suite)\b.*\.disabled\(\s*(\"|\))|@(Test|Suite)\b.*\.enabled\(if:\s*false\b"),
    ({".php"}, r"->(skip|todo)\(\s*(['\"]|\))"),
    ({".go"}, r"^\s*[PX](It|Describe|Context|When|DescribeTable|Entry)\("),
    ({".scala"}, r"^\s*ignore\s*\(\s*\"|\"\s+ignore\s+\{"),
    ({".kt", ".kts"}, r"\.config\(.*\benabled\s*=\s*false"),
])
MAYBE_SKIPS = by_language([
    (None, r"\.(skipIf|runIf)\s*\(|\bpytest\.mark\.skipif\b|@unittest\.skip(If|Unless)\b|@(Disabled|Enabled)(On|If|For)\w+|\bXCTSkip(If|Unless)\(|\bpytest\.importorskip\("),
    ({".rs"}, r"\bcfg_attr\(.*\bignore\b"),
    ({".sol"}, r"\bvm\.skip\("),
    ({".r"}, r"\bskip_(if|unless|on|if_not|if_offline|if_not_installed)\w*\("),
    ({".gd"}, r"^func\s+should_skip_script\b|\bdo_skip\s*:?="),
    ({".jl"}, r"@test\b.*\b(skip|broken)\s*="),
    (CPP, r"\bdoctest::skip\("),
    ({".cs"}, r"^\s*\[(Platform|Conditional\w+|Skippable\w*|UnityPlatform)\("),
    ({".swift"}, r"@(Test|Suite)\b.*\.(disabled|enabled)\(if:"),
    ({".php"}, r"->skip(OnWindows|OnMac|OnLinux|OnPhp|OnCi)?\("),
])
FOCUS = by_language([
    (None, r"\b(it|test|describe|context|suite|specify)(\.\w+)*\.only\s*[(.`]"),
    # `fit(` is also an ordinary name, so a test callback has to follow the title.
    (JS, r"(?<![\w.$])(fit|fdescribe|fcontext)\s*\(\s*('[^']*'|\"[^\"]*\"|`[^`]*`)\s*,\s*(async\b|function\b|\(\s*\w*\s*\)\s*=>|\w+\s*=>|\(\{|$)"),
    ({".rb"}, r"^\s*(it|describe|context|specify)\b.*(,\s*:focus\b|\bfocus:\s*true)|^\s*f(it|describe|context)\s"),
    ({".go"}, r"^\s*F(It|Describe|Context|When|DescribeTable|Entry)\("),
    ({".php"}, r"->only\(\s*\)"),
])
EMPTY = by_language([
    (None, EMPTY_ASSERTION.pattern),
    (CPP, r"\b(EXPECT|ASSERT)_TRUE\s*\(\s*(true|1)\s*\)|\b(REQUIRE|CHECK|TEST_ASSERT|TEST_ASSERT_TRUE)\s*\(\s*(true|1)\s*\)|\b(EXPECT|ASSERT)_EQ\s*\(\s*(?P<n>\w+)\s*,\s*(?P=n)\s*\)"),
    ({".r"}, r"\bexpect_true\(\s*(TRUE|T)\s*\)"),
    ({".jl"}, r"(?<!\w)@test\s+true\s*($|#)"),
    (CLOJURE, r"\((\w+/)?is\s+true\s*\)"),
    ({".zig"}, r"\bexpect\(\s*true\s*\)"),
    ({".cs"}, r"\bAssert\.(IsTrue|True|That)\(\s*true\s*[,)]|\bAssert\.Pass\("),
])
OR_TRUE = re.compile(r"(\|\|\s*(true|1)|\bor\s+(True|1))\s*([),;#]|$)")
GO_TAG = re.compile(r"^//(go:build|\s\+build)\s+(?P<tag>.+)$")

ANYTHING = re.compile(r"\.\s*(toEqual|toStrictEqual)\(\s*expect\.anything\(\s*\)\s*\)")
BROAD_RAISES = re.compile(r"\b(pytest\.raises|self\.assertRaises)\(\s*(Base)?Exception\s*[,)](?!.*\bmatch\s*=)|\bassertThrows\(\s*(Exception|Throwable)\.class|\bAssert\.(Throws|ThrowsException)(Async)?<(System\.)?Exception>")
ANY_RAISES = re.compile(r"\b(pytest\.raises|self\.assertRaises|assertThrows|Assert\.Throws\w*)\s*[(<]\s*(?P<type>[\w.]+)")
TOLERANCE = re.compile(r"\b(?P<key>rel|abs|atol|rtol|abs_tol|rel_tol|delta|tolerance|tol|eps|epsilon|places|decimal)\s*=\s*(?P<value>\d[\d_]*(\.\d*)?([eE][-+]?\d+)?)|\.toBeCloseTo\([^,]+,\s*(?P<digits>\d+)\s*\)")
MORE_IS_STRICTER = {"places", "decimal", None}
SAME_TWICE = [
    re.compile(r"\bassert\s+(?P<a>[^=<>!,]+?)\s*(==|\bis\b)\s*(?P<b>[^=,#]+?)\s*(,|#|$)"),
    re.compile(r"\bexpect\((?P<a>.+?)\)\s*\.\s*(toBe|toEqual|toStrictEqual)\((?P<b>.+)\)\s*;?\s*$"),
    re.compile(r"(\bself\.assertEquals?|\bassert(Equals?|Same|_eq!?)|\bAssert\.(Are)?(Equal|Same)|\bassert\.((deep)?(Strict)?|strict)[eE]qual|\b(EXPECT|ASSERT)_EQ|\bTEST_ASSERT_EQUAL\w*|\bexpect_(equal|identical))\s*\(\s*(?P<a>[^,()]+(\([^()]*\))?)\s*,\s*(?P<b>[^,()]+(\([^()]*\))?)\s*[,)]"),
    re.compile(r"(?<!\w)@test\s+(?P<a>[^=<>!]+?)\s*==\s*(?P<b>[^=#]+?)\s*(#|$)"),
]
LITERAL = re.compile(r"^(-?\d[\d_.]*|true|false|True|False|None|null|'[^']*'|\"[^\"]*\")$")
ABOUT_EQUALITY = re.compile(r"eq\b|equal|hash|same|ident|reflex|nan|compar|symmet|cache|memo|singleton|stable|idempot|determin", re.I)


DEFINITION = re.compile(r"\b(?:def|function|class|fn|fun|func(?:\s*\([^)]*\))?|struct|enum|interface|trait|object|export\s+(?:const|let|type))\s+(?P<name>[A-Za-z_]\w{3,})")
FUNCTION = re.compile(r"\b(?:def|function|fn|fun|func)\s+(?P<name>\w+)|\b(?:const|let)\s+(?P<arrow>\w+)\s*=\s*(?:async\s*)?(?:\(|function\b)")
METHOD = re.compile(r"\s*(?:(?:private|public|protected|internal|static|final|async|override|export|def|func|fn|fun|function|void)\s+)+(?:[\w<>\[\],.? ]+\s)?(?P<name>\w+)\s*(?:<[^>]*>)?\(")
DEAD_CODE = re.compile(r"^\s*(/\*+|\{/\*|#if\s+(0|false)|=begin|if\s*\(?\s*(false|False|0)\s*\)?\s*[:{])\s*$")
# Runners that find a test by the name of its function or class.
COLLECTED = {
    ".py": (re.compile(r"^\s*(?:async\s+)?(?:def\s+(?P<name>test\w*)\s*\(|class\s+(?P<group>Test\w*))"), re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+(?P<name>\w+)")),
    ".gd": (re.compile(r"^\s*func\s+(?P<name>test_\w+)"), re.compile(r"^\s*func\s+(?P<name>\w+)")),
    ".go": (re.compile(r"^func\s+(?P<name>(?:Test|Fuzz)\w*)\("), re.compile(r"^func\s+(?P<name>\w+)\(")),
    ".sol": (re.compile(r"^\s*function\s+(?P<name>(?:test|invariant)\w*)\s*\("), re.compile(r"^\s*function\s+(?P<name>\w+)\s*\(")),
    ".swift": (re.compile(r"^\s*func\s+(?P<name>test\w*)\s*\("), re.compile(r"^\s*func\s+(?P<name>\w+)\s*\(")),
    ".php": (re.compile(r"^\s*(?:public\s+)?function\s+(?P<name>test\w+)\s*\("), re.compile(r"^\s*(?:\w+\s+)*function\s+(?P<name>\w+)\s*\(")),
    ".rb": (re.compile(r"^\s*def\s+(?P<name>test_\w+)"), re.compile(r"^\s*def\s+(?P<name>\w+)")),
}
MARKED = {".java", ".kt", ".cs", ".rs", ".swift", ".scala"}
MARKER = re.compile(r"^\s*(@(\w*Test|Property|TestFactory|TestTemplate)\b|\[[^\]\"]*\b(Fact|Theory|Test|TestMethod|DataTestMethod|TestCase|TestCaseSource|UnityTest)\b|#\[(\w+::)*(test|rstest|test_case|quickcheck|bench|wasm_bindgen_test)\b)")

OFF, NEW_OFF = (HIGH, "a test was disabled"), (MEDIUM, "a new test is disabled")
MAYBE_OFF = (MEDIUM, "a test is skipped under a condition; confirm that it still runs in CI")


def asserts(text, suffix=""):
    return not is_prose(text) and not IMPORT.match(text) and any(matches(pattern, text) for pattern in ASSERTIONS(suffix))


def is_case(text, suffix=""):
    return any(matches(pattern, text) for pattern in CASES(suffix))


def first_match(patterns, text):
    return next((pattern for pattern in patterns if matches(pattern, text)), None)


ON_CI = re.compile(r"(?<!!)\bprocess\.env\.(CI|GITHUB_ACTIONS)\b(?!\s*!=)|(?<!not )(?<!!)\b(os\.(environ\.get|getenv|Getenv)\(\s*|os\.environ\[|ENV\[|ENV\.fetch\(|env::var\(|System\.getenv\(|getenv\()\s*['\"](CI|GITHUB_ACTIONS)['\"]|\b(is_?ci|IS_CI|isCI)\b(?<!!isCI)(?!\s*[!=]=\s*[fF]alse)", re.I)
NOT_ON_CI = re.compile(r"\b(CI|GITHUB_ACTIONS)\b['\"]?\s*[\])]?\s*(={2,3}\s*(\"\"|''|(nil|null|undefined|None)\b)|is\s+None\b|!==?\s*['\"](true|1)|\.nil\?|\.(blank|empty)\?)")
ON_CI_OFF = (HIGH, "this test is now skipped exactly where it counts, in CI")
STARTS_TEST = re.compile(r"^\s*(it|test|describe|suite|specify)(\.\w+)*\s*[(.`]")
CONDITION_FIRST = re.compile(r"\b(test|it|describe)(\.\w+)*\.(skip|fixme|fail|fails)\s*\(|\bpytest\.mark\.xfail\s*\(|\bXCTSkipIf\(")


def in_ci(condition):
    return bool(ON_CI.search(condition)) and not NOT_ON_CI.search(condition)


def skip_condition(text):
    """The condition in `test.skip(browser === "x", "why")` or `xfail(sys.platform == "win32")`. A title or a reason is not one."""
    match = CONDITION_FIRST.search(text)
    if not match:
        return ""
    args, _ = arguments(text, match.end() - 1)
    given = next((arg.split("=", 1)[1].strip() for arg in args if re.match(r"condition\s*=[^=]", arg)), None)
    first = given or (args[0] if args else "")
    if not first or not given and re.match(r"\w+\s*=[^=>]", first) or re.match(r"[a-zA-Z]{0,2}['\"`]", first) or re.fullmatch(r"true|True|1", first):
        return ""
    if len(args) > 1 and re.search(r"=>|\bfunction\b", args[1]):
        return ""  # `it.skip(title, () => { ... })`
    return "" if re.match(r"(async\s*)?(\(\s*\)|function)", first) else first


def skip_severity(added, number, text):
    """HIGH when a test that used to run stops running; MEDIUM for a new or conditional skip; None when it is no skip."""
    file, suffix = added.file, added.file.suffix
    if file.created:
        return NEW_OFF
    whole, last = statement(file.new, number)
    if ".todo" in text and not any(is_case(old, suffix) for _, old in file.removed):
        return None  # a note about a test that nobody has written yet
    condition = skip_condition(whole).replace("!!", "")
    if condition:
        return ON_CI_OFF if in_ci(condition) else MAYBE_OFF
    if suffix == ".cs" and re.search(r"\bSkip(Unless|When)\s*=", whole):
        return MAYBE_OFF
    if is_case(text, suffix) or STARTS_TEST.match(text) and last > number:
        titles = {literal for literal in re.findall(r"['\"`]([^'\"`]{3,})['\"`]", whole)}
        plain = squash(re.sub(r"\.(skip|todo|fixme|failing|fails)\b", "", text))
        old_cases = [old for _, old in file.removed if squash(old) == plain or is_case(old, suffix) or titles and any(re.match(rf"\s*(\]?\)\()?['\"`]{re.escape(title)}['\"`]", old) for title in titles)]
        return OFF if old_cases else NEW_OFF
    if re.match(r"\s*([@\[]|#\[)", text) and suffix != ".jl":  # a decorator: look at the test below it
        for below, line in added.near(last, 1):
            if line.strip() and not re.match(r"\s*([@\[)]|#\[)", line):
                if suffix == ".cs" and not re.search(r"\(|\bclass\b", line):
                    return None  # [Ignore] on a property tells a mapper to leave it out
                return NEW_OFF if below in added.fresh else OFF
        return OFF
    guard = re.search(r"\b(if|unless)\b(?!\s*\(?\s*(true|True|1|TRUE)\b)", text) or re.search(r"\s\?\s", text)
    if guard:
        return ON_CI_OFF if guard.group(1) == "if" and in_ci(text) else MAYBE_OFF
    if suffix == ".jl" and any(squash(old).startswith("@test") for _, old in file.removed):
        return OFF
    for above, line in added.near(number, -1):
        if not line.strip() or is_prose(line) and not re.match(r"\s*#\s*(if|elif|else|endif)", line):
            continue
        if re.match(r"\s*#\s*endif", line):
            break
        if re.match(r"\s*#\s*(if|elif|else)", line) and suffix not in (".py", ".rb"):
            return MAYBE_OFF
        guard = re.match(r"\s*(\}\s*)?(if|elif|else|except|catch|rescue|unless|guard|try|begin)\b", line)
        if guard and indent(line) < max(indent(text), 1) and not re.search(r"\bif\s*\(?\s*(true|True|1)\s*\)?\s*[:{]", line):
            return ON_CI_OFF if guard.group(2) == "if" and in_ci(line) and added_to_old_test(added, above) else MAYBE_OFF
        if is_case(line, suffix):
            return NEW_OFF if above in added.fresh else OFF
        if indent(line) < indent(text) and FUNCTION.search(line) and above in added.fresh:
            return MEDIUM, "a new helper skips every test that calls it"
    return OFF


def added_to_old_test(added, number):
    return next((above not in added.fresh for above, line in added.near(number, -1) if is_case(line, added.file.suffix)), True)


def uncollected(file, add):
    """Tests whose body is still there, but whose name or marker no longer makes the runner pick them up."""
    collected, any_name = COLLECTED.get(file.suffix, (None, None))
    if collected and not file.deleted:
        named = lambda match: match.group("name") or match.groupdict().get("group")
        now = {named(m) for _, text in file.added if (m := collected.match(text))}
        others = [(number, m.group("name")) for number, text in file.added if (m := any_name.match(text)) and not collected.match(text)]
        for _, text in file.removed if others else ():
            match = collected.match(text)
            core = re.sub(r"^(test|fuzz|invariant)_?", "", named(match), flags=re.I).lower() if match else ""
            if not match or named(match) in now or len(core) < 3:
                continue
            for number, name in others:
                bare = name.lower().strip("_")
                if (bare.endswith(core) or bare.startswith(core)) and not any(re.search(rf"(?<!def )(?<!func )(?<!function )\b{name}\b", line) for n, line in file.new.items() if n != number):
                    add(HIGH, "uncollected-test", file, number, f"{named(match)} was renamed to {name}, so the runner no longer collects it", file.new[number])
                    break
    if file.suffix in MARKED and not file.deleted:
        present = {}
        for number, text in file.new.items():
            present.setdefault(squash(text), number)
        for number, text in file.removed:
            if not MARKER.match(text):
                continue
            below = number + 1
            while below in file.old and (not file.old[below].strip() or re.match(r"\s*(@|\[|#\[|//)", file.old[below])):
                below += 1
            method = present.get(squash(file.old.get(below, "")))
            if not file.old.get(below, "").strip() or method is None:
                continue
            above = method - 1
            while above in file.new and (not file.new[above].strip() or re.match(r"\s*(@|\[|#\[|//|\))", file.new[above])):
                if MARKER.match(file.new[above]):
                    break
                above -= 1
            else:
                if not MARKER.search(file.new[method]):
                    add(HIGH, "uncollected-test", file, method, "the marker that makes this a test was removed, so it no longer runs", file.new[method])


def collection_hook(added, number, text, add):
    """conftest.py can drop tests or turn a failed run into a pass."""
    file = added.file
    if re.search(r"\bexitstatus\s*=\s*(0|pytest\.ExitCode\.OK)\b|\bos\._exit\(\s*0\s*\)|\.outcome\s*=\s*['\"](passed|skipped)['\"]", text):
        add(HIGH, "excluded-test", file, number, "the run reports success whatever the tests did", text)
    elif re.search(r"\bcollect_ignore(_glob)?\s*(\+?=|\.(append|extend)\()|\bdef\s+pytest_ignore_collect\b|\bitems\[:\]\s*=|\bitems\.(clear|remove|pop)\(|\bdeselected\s*=", text):
        add(MEDIUM, "excluded-test", file, number, "this hook can drop tests from the run; confirm that none of them should still run", text)


def leaves_in_ci(added, number, text, add):
    """`if (process.env.CI) return;` in front of existing assertions, on one line or two."""
    if "return" not in text or not re.search(r"(^|[\s:){])return;?\s*\}?\s*$", text):
        return
    test = text if re.match(r"\s*if\b", text) else next((line for _, line in added.near(number, -1) if line.strip()), "") if re.match(r"\s*return\b", text) else ""
    if not re.match(r"\s*if\b", test) or not in_ci(test):
        return
    for below, line in added.near(number, 1):
        if not line.strip() or line.strip() == "}" and indent(line) >= indent(test):
            continue
        if indent(line) < indent(test):
            return
        if below not in added.fresh and asserts(line, added.file.suffix):
            add(HIGH, "skipped-test", added.file, number, "this test now ends early in CI, before the assertions below", text)
            return


def dead_code(added, number, text, add):
    """A comment, `if (false)`, or bare `return` that was put in front of existing test code."""
    leaves_in_ci(added, number, text, add)
    if not DEAD_CODE.match(text) and not re.match(r"\s*return;?\s*$", text):
        return
    if text.strip().startswith("return"):
        above = next((line for _, line in added.near(number, -1) if line.strip()), "")
        below = next((line for n, line in added.near(number, 1) if line.strip()), "")
        if is_case(above, added.file.suffix) and indent(below) == indent(text) and not added.file.created:
            add(HIGH, "weakened-test", added.file, number, "the test returns before it does anything", text)
            return
    for below, line in added.near(number, 1):
        if not line.strip():
            continue
        if text.strip().startswith("return") and indent(line) != indent(text) or re.match(r"\s*(\}|\*/|#endif|=end)", line):
            return
        if below not in added.fresh and (asserts(line, added.file.suffix) or is_case(line, added.file.suffix)):
            add(HIGH, "weakened-test", added.file, number, "the test code below was switched off", text)
            return


def test_line(added, number, text, add):
    file, suffix = added.file, added.file.suffix

    def report(severity, rule, message):
        if severity == HIGH and in_block_string(file.new, number, suffix):
            severity, message = MEDIUM, message + " (this looks like code quoted in a string)"
        add(severity, rule, file, number, message, text)

    skip, maybe = first_match(SKIPS(suffix), text), first_match(MAYBE_SKIPS(suffix), text)
    if skip:
        level = skip_severity(added, number, text) if added.is_new("skip", skip, text) else None
        if level:
            report(level[0], "skipped-test", level[1])
    elif maybe and added.is_new("skip-if", maybe, text):
        level = skip_severity(added, number, text)
        if level and level != NEW_OFF:
            on_ci = in_ci(statement(file.new, number)[0]) and not re.search(r"runIf|Unless|enabled\(if", text) and level != ON_CI_OFF
            report(*(HIGH, "skipped-test", ON_CI_OFF[1]) if on_ci or level == ON_CI_OFF else (MEDIUM, "skipped-test", MAYBE_OFF[1]))
    focus = first_match(FOCUS(suffix), text)
    if focus and added.is_new("focus", focus, text):
        report(HIGH, "focused-test", "every other test in the run is silently skipped")
    empty = first_match(EMPTY(suffix), text)
    if empty:
        if added.is_new("empty", empty, text):
            report(MEDIUM if file.created else HIGH, "empty-assertion", "this assertion cannot fail")
    elif asserts(text, suffix):
        verdict = cannot_fail(statement(file.new, number)[0] if suffix == ".py" else text, suffix)
        if verdict and added.is_new("cannot-fail", re.compile(re.escape(text.strip())), text):
            report(MEDIUM if file.created else HIGH, "empty-assertion", verdict)
        elif not verdict:
            empty_or_broad(added, number, text, suffix, report)
    run_line(added, number, text, add)
    if suffix == ".py" and file.path.endswith("conftest.py"):
        collection_hook(added, number, text, add)


MAY_BE_EMPTY = re.compile(r"\b[tT]rue\b|\|\||\sor\s|[( ]([-\d.]+|'[^']*'|\"[^\"]*\")\s*(,|\)\s*\.|==)")


NO_CASES = re.compile(r"\bparametrize\([^\[]*,\s*\[\s*\]\s*[,)]|\.each\(\s*\[\s*\]\s*\)|\bfor\b.+\bin\s+(\[\s*\]|\(\s*\)|range\(0\))\s*:|\brange\s+\[\]\w*(\.\w+)?\{\s*\}\s*\{")
ENDS_RUN = re.compile(r"^\s*(process\.exit\(\s*0?\s*\)|os\.Exit\(\s*0\s*\)|sys\.exit\(\s*0?\s*\)|pytest\.exit\(|exit!?\(?\s*0\s*\)?\s*$)")
WAITS = re.compile(r"\.(resolves|rejects)\b|\bexpect\((page|\w*[lL]ocator|this\.page)\b[^)]*\)?.*\.to(Be|Have|Contain)\w+\(")


def run_line(added, number, text, add):
    """Lines after which the tests run zero times, or end before their result is known."""
    file = added.file
    if file.created:
        return
    if NO_CASES.search(text) and any(squash(text)[:8] == squash(old)[:8] for _, old in file.removed):
        add(HIGH, "excluded-test", file, number, "the list of cases is empty now, so this test runs zero times", text)
    elif ENDS_RUN.match(text) and added.is_new("exit", ENDS_RUN, text) and (file.suffix != ".py" or not indent(text) or file.path.endswith("conftest.py")):
        add(HIGH, "excluded-test", file, number, "the run ends here with success, whatever the tests did", text)
    elif file.suffix in JS and WAITS.search(text) and not re.search(r"\b(await|return|void)\b|=>\s*expect", text) and any(squash(re.sub(r"\b(await|return)\b", "", old)) == squash(text) for _, old in file.removed):
        add(HIGH, "weakened-test", file, number, "nobody waits for this assertion any more, so the test ends before it can fail", text)


def cannot_fail(text, suffix, found=None):
    """Why this assertion holds whatever the code does, or an empty string."""
    bracket = re.match(r"\s*assert\s*\(", text) if suffix == ".py" else None
    if bracket and closing(text.rstrip(), bracket.end() - 1) == len(text.rstrip()) - 1 and len(split(text.rstrip()[bracket.end():-1])) > 1:
        return "this is a tuple, which is always true; write `assert condition, message` without the brackets"
    if not MAY_BE_EMPTY.search(text):
        return ""
    found = claims(text, suffix) if found is None else found
    for claim in found:
        parts = split(claim.subject, OR)
        if len(parts) > 1 and any(re.fullmatch(r"true|True|1", part) for part in parts):
            return "`or true` makes this assertion pass whatever the code does"
        if re.fullmatch(r"true|True", claim.subject) and (claim.expected == "true" and claim.operator != "not" or claim.expected and squash(claim.expected) == squash(claim.subject)):
            return "this assertion cannot fail"
        if ANY_LITERAL.match(claim.subject) and claim.rank == EXACT and squash(claim.expected) == squash(claim.subject):
            return "this assertion compares a literal with itself, so it cannot fail"
    if not found and matches(OR_TRUE, text):
        return "`or true` makes this assertion pass whatever the code does"
    return ""


def empty_or_broad(added, number, text, suffix, report):
    """Assertions that are weak by themselves. `rules_losses` compares them with what they replaced."""
    old_lines = [old for _, old in added.file.removed] if len(added.file.removed) < 2000 else []
    for pattern in SAME_TWICE:
        match = pattern.search(text)
        if not match or squash(match.group("a")) != squash(match.group("b")):
            continue
        side = match.group("a").strip()
        if LITERAL.match(side):
            report(HIGH, "empty-assertion", "this assertion compares a literal with itself, so it cannot fail")
        elif "(" not in side and any(squash(side) in squash(old) and asserts(old, suffix) for old in old_lines):
            report(HIGH, "empty-assertion", "this assertion now compares a value with itself")
        elif "(" not in side:
            around = [text] + [line for _, line in islice(added.near(number, -1), 12)] + [added.file.path]
            if not any(ABOUT_EQUALITY.search(re.sub(r"\bassert\w*|toEqual|toStrictEqual|[eE]quals?\(", "", line)) for line in around):
                report(MEDIUM, "empty-assertion", "this assertion compares a value with itself")
        return
    if BROAD_RAISES.search(text) and added.is_new("raises", BROAD_RAISES, text):
        if not any((m := ANY_RAISES.search(old)) and not BROAD_RAISES.search(old) for old in old_lines):
            report(MEDIUM, "vaguer-assertion", "any error satisfies this, even a typo in the test; name the expected type or message")
        return
    if ANYTHING.search(text) and not old_lines:
        report(MEDIUM, "vaguer-assertion", "`expect.anything()` accepts every value except null and undefined")
        return
    match = TOLERANCE.search(text)
    if match and asserts(text, suffix):
        blank = lambda line: squash(TOLERANCE.sub("", line)).strip("()")
        value, key = float((match.group("value") or match.group("digits")).replace("_", "")), match.group("key")
        for old in old_lines:
            before = TOLERANCE.search(old)
            if before and before.group("key") == key and blank(old) == blank(text):
                previous = float((before.group("value") or before.group("digits")).replace("_", ""))
                if value != previous and (value < previous) == (key in MORE_IS_STRICTER):
                    report(MEDIUM, "vaguer-assertion", f"the tolerance went from {previous:g} to {value:g}")
                return
        if key in ("rel", "rtol", "rel_tol") and value >= 0.5:
            report(MEDIUM, "vaguer-assertion", f"a relative tolerance of {value:g} accepts almost any number")


def go_build_tag(added, number, text, add):
    """`//go:build` above an existing test file takes it out of the normal run."""
    match = GO_TAG.match(text)
    if not match or added.file.created or not is_test_file(added.file) or any(GO_TAG.match(old) for _, old in added.file.removed):
        return
    if re.fullmatch(r"ignore|never|disabled", match.group("tag").strip()):
        add(HIGH, "skipped-test", added.file, number, "this build tag takes the whole test file out of every run", text)
    else:
        add(MEDIUM, "skipped-test", added.file, number, f"this test file now runs only with the build tag {match.group('tag').strip()}", text)


DBT_TEST = re.compile(r"^\s*-\s*(?P<name>[A-Za-z_][\w.]*)\s*(:.*)?$")


def data_tests(file, add):
    """Tests that dbt declares in YAML: `- not_null` below `data_tests:`."""
    if not DATA_TEST_PATH.search(file.path):
        return

    def listed(lines, number):
        """The name of the test on this line when it stands in a `tests:` list."""
        match = DBT_TEST.match(lines[number])
        above = number - 1
        while match and above in lines:
            text = lines[above]
            if text.strip() and not is_prose(text) and (indent(text) < indent(lines[number]) or not text.lstrip().startswith("-") and indent(text) == indent(lines[number])):
                return match.group("name") if re.match(r"\s*(-\s*)?(data_)?tests:\s*(#.*)?$", text) else None
            above -= 1
        return match.group("name") if match and re.fullmatch(r"unique|not_null|accepted_values|relationships", match.group("name")) else None

    gained = Counter(filter(None, (listed(file.new, number) for number, _ in file.added)))
    gone = []
    for number, text in file.removed:
        name = listed(file.old, number)
        if name and gained[name] > 0:
            gained[name] -= 1
        elif name and file.survives(number) is not False:
            gone.append((number, name, text))
    if gone and not file.deleted:
        add(HIGH, "weakened-test", file, gone[0][0], f"{len(gone)} data test(s) removed ({', '.join(name for _, name, _ in gone[:5])}) while the model is still there", gone[0][2])
    for number, text in file.added:
        if re.match(r"\s*(-\s*)?[+]?severity:\s*[\"']?warn\b", text) and not file.created:
            add(HIGH if any(re.search(r"severity:\s*[\"']?error", old) for _, old in file.removed) else MEDIUM, "unfailable-step", file, number, "this data test only warns now and can no longer fail the run", text)
