"""Reads one assertion: what it checks (the subject), how strictly (the rank), and against which value.

Two assertions about the same thing can then be compared across test frameworks. It is a reader for single
statements, not a parser of a language. What it does not know gets the rank None and is never called weaker.
Standard library only."""

import re

# From strict to loose. TRUTHY: any value that counts as true. PRESENT: anything that is not null.
EXACT, PARTIAL, BOUND, TRUTHY, PRESENT = 50, 40, 30, 25, 20
CHECKS = {EXACT: "an exact value", PARTIAL: "a part of the value", BOUND: "a limit, a type, or one excluded value", TRUTHY: "that the value counts as true",
          PRESENT: "that something is there"}

MATCHERS = {}
for _rank, _names in {
    EXACT: """be equal equals eq eql eqls equalto isequalto deepequal strictequal deepstrictequal looseequal strictdeepequal toequal tobe tostrictequal same issame issameas sameas identical
        identicalto is equivalent equivalentto beequivalentto equalvalues exactly length lengthof havelength tohavelength len hassize size count counts havecount tohavecount text tohavetext
        tohavevalue tohaveurl tohavetitle tohaveattribute havetext havevalue null isnull benull tobenull nil isnil benil none isnone undefined tobeundefined empty isempty beempty tobeempty nan zero iszero
        noerror nilerror listequal dictequal setequal tupleequal sequenceequal countequal multilineequal arrayequal arrayalmostequal allclose frameequal seriesequal elementsmatch jsoneq yamleq
        almostequal almostequals closeto becloseto tobecloseto approx indelta inepsilon doublesequal floateq doubleeq near streq containsexactly containsexactlyinanyorder
        errorcode equalserror equalerror erroris matcherror calledwith havebeencalledwith tohavebeencalledwith calledoncewith calledonceexactlywith calledexactlyoncewith havebeencalledoncewith havebeencalledoncewithexactly
        lastcalledwith havebeenlastcalledwith tohavebeenlastcalledwith nthcalledwith havebeennthcalledwith tohavebeennthcalledwith tohavebeencalledexactlyoncewith tohavebeencalledonceexactlywith haveanycall hascalls
        notcalled neverinvoked returnedwith tohavereturnedwith toberejectedwith resolvedtoequal inlinesnapshot matchinlinesnapshot tomatchinlinesnapshot throwserrormatchinginlinesnapshot""",
    PARTIAL: """contain contains tocontain containsstring include includes match matches tomatch regex regexmatch regexpmatches regexp rx matchesregex matchobject tomatchobject like
        containequal tocontainequal containtext tocontaintext subset dictcontainssubset containssubset superset startwith startswith endwith endswith stringstartswith stringendswith haskey havekey arrayhaskey
        property haveproperty tohaveproperty key keys containkey containskey containsentry errorcontains error_contains snapshot matchsnapshot tomatchsnapshot matchimagesnapshot tohavescreenshot beoneof isoneof isin oneof in
        member members calledonce calledtwice calledthrice havebeencalledtimes tohavebeencalledtimes tohavebeencalledonce havebeencalledonce callcount tohavereturnedtimes numberofcalls times""",
    BOUND: """greater greaterequal greaterthan greaterthanorequal greaterorequal greaterthanorequalto less lessequal lessthan lessthanorequal lessorequal lessthanorequalto gt gte ge lt lte le above below atleast atmost
        greaterthanorequalto begreaterthan tobegreaterthan tobegreaterthanorequal belessthan tobelessthan tobelessthanorequal within between inrange beinrange positive negative ispositive isnegative
        isinstance isinstanceof instance instanceof beinstanceof tobeinstanceof istype typeof tobetypeof expecttypeof beoftype beassignableto isassignablefrom kindof beakindof bea bean a an implements errortype
        haslengthgreaterthan hassizegreaterthan lengthgreaterthan""",
    TRUTHY: "ok true istrue betrue tobetrue truthy betruthy tobetruthy false isfalse befalse tobefalse falsy befalsy befalsey tobefalsy satisfies satisfy",
    PRESENT: """defined tobedefined exist exists beset isset called havebeencalled tohavebeencalled invoked havereturned tohavereturned error iserror nothrow doesnotthrow tobevisible bevisible tobeattached
        tobeinthedocument beinthedocument present ispresent haveoccurred haveerrored""",
}.items():
    MATCHERS.update(dict.fromkeys(_names.split(), _rank))
EMPTY_KINDS = re.compile(r"^(is|be|tobe)?(null|nil|none|undefined|empty|nan|zero)$")
NULL_KINDS = re.compile(r"^(is|be|tobe)?(null|nil|none|undefined)$")
ANY_VALUE = re.compile(r"^(!=|(tobe)?defined|(is|be|tobe)?(null|nil|none|undefined)|does not throw)$")  # claims of rank PRESENT that hold for 0 and false too
RAISES = re.compile(r"^(to|will|expect)?(throws?|raises?|raiseerror|throwerror|throwexception|throwsexception|raisesregexp?|throwsany|throwsexactly|thrownby|throwserror|rejects|panics|panicswitherror|panicswithvalue"
                    r"|throwexactly|throwasync|throwsasync|throwsanyasync|throwsexceptionasync|bethrown|reverts?|revertedwith|berejectedwith|expectexception|failure)$")
ANY_ERROR = re.compile(r"^(Base|Standard)?(Exception|Error|Throwable|RuntimeError|RuntimeException|StandardError)$")
WILDCARD = re.compile(r"\bexpect\.any(thing)?\(|\b(mock\.)?ANY\b|\bmatch\.any\b|\b(any|anyInt|anyString|anyLong|anyList|anyMap|anyBoolean)\(\s*\)|\bgomock\.Any\(|\bIt\.IsAny<|\bArg\.Any<|\b(kind_of|instance_of|an_instance_of|a_kind_of)\(|\banything\b(?!\s*:)")
CONTAINING = re.compile(r"^\s*(expect\.)?(objectContaining|arrayContaining|stringContaining|stringMatching|hash_including|array_including|a_string_including|a_hash_including)\s*\(")
NULLISH = re.compile(r"^(None|null|nil|undefined|NULL|nullptr|Nil)$")
YES = re.compile(r"^(true|True|TRUE|false|False|FALSE)$")
EMPTYISH = re.compile(r"^(None|null|nil|undefined|NULL|0|false|False|\[\]|\{\}|\(\)|''|\"\"|``|set\(\)|dict\(\)|list\(\)|\[\]\w+\{\})$")
LITERAL = re.compile(r"^[-+]?(\d[\w.]*|true|false|True|False|TRUE|FALSE|None|null|nil|undefined|NULL|nullptr|\[\]|\{\}|[a-zA-Z]{0,3}\"(\\.|[^\"\\])*\"|[a-zA-Z]{0,3}'(\\.|[^'\\])*'|`[^`$]*`)$|^:\w+$")
NUMBER = re.compile(r"^[-+]?\d[\d_]*(\.\d+)?$")
LENGTH = re.compile(r"^(?:len|count|sizeof|strlen|length|iterator_count)\((?P<call>.*)\)$|^(?P<attr>.*?)(?:\??\.|->)(?:length|size|count|Count|Length|len)(?:\(\))?$")
WRAPPED = re.compile(r"^(?:await\s+|try!?\s+|&mut\s+|&|\*(?=[a-z])|\+(?=\w))")
TRAILING = re.compile(r"(\.unwrap\(\)|\.await|\.clone\(\)|\.to_string\(\)|\.to_owned\(\)|\.as_str\(\)|\.as_ref\(\)|\.sort\(\)|!)$")
# Names that say nothing about the code under test.
GENERIC = frozenset("""if for while switch return and or not in is assert expect len str int float bool list set dict tuple sorted sum any all min max abs round repr type isinstance hasattr getattr iter next enumerate zip range map
    filter print format get put add append push pop join split strip trim keys values items entries json parse stringify dumps loads string number boolean object array date symbol bigint promise tostring to_string valueof
    length size count equals hashcode clone unwrap expect_err ok err some none to_owned as_ref as_str collect into from new vec error errorf fatal fatalf log helper run errors is_ok is_err require assertthat then when given
    mock patch fn spyon mocked eq ne be to test it describe context func function async await len string byte bytes make copy close open read write path fmt sprintf println concat slice includes contains startswith endswith find
    first last text only equal equalto that should size_t static_cast move std make_unique make_shared of aslist tolist toarray to_a to_h to_s to_i tap each select array_keys array_map array_values call apply bind only with
    encode decode replace lower upper tolowercase touppercase match search sort reverse item tobe toequal deepequal sprintf set_trace asyncio resolve reject all allsettled""".split())


class Claim:
    """One thing that a test insists on."""
    __slots__ = ("number", "text", "subject", "base", "rank", "expected", "matcher", "operator", "wildcards", "scope", "header", "root", "run", "names", "place")

    def __init__(self, text, subject="", rank=None, expected="", matcher="", operator=""):
        self.text, self.rank, self.expected, self.matcher, self.operator = text, rank, expected.strip(), matcher, operator
        self.subject = bare(subject)
        inner = LENGTH.match(self.subject)
        self.base = bare(inner.group("call") or inner.group("attr") or "") if inner else self.subject
        self.wildcards = len(WILDCARD.findall(expected))
        self.number, self.scope, self.header, self.root, self.run, self.names, self.place = 0, None, None, None, 0, None, None


def bare(text):
    """An expression without its layout, brackets around it, and calls that do not change what is checked."""
    text = re.sub(r"\s+", " ", re.sub(r"['`]", '"', text)).strip().rstrip(";,").strip()
    while True:
        before = text
        text = WRAPPED.sub("", text)
        text = TRAILING.sub("", text).strip()
        if text.startswith("(") and closing(text, 0) == len(text) - 1:
            text = text[1:-1].strip()
        if text == before:
            return re.sub(r"\s*([^\w\s])\s*", r"\1", text)


def closing(text, at):
    """The position of the bracket that closes the one at `at`, or -1."""
    depth, quote, index = 0, "", at
    while index < len(text):
        char = text[index]
        if char == "\\" and quote:
            index += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "\"`" or char == "'" and text.find("'", index + 1) > 0 and not (index and text[index - 1].isalnum() and text[index - 1] not in "bfru"):
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if not depth:
                return index
        index += 1
    return -1


def split(text, separator=","):
    """Parts of a text at a separator that stands outside brackets and quotes. The separator may be a pattern."""
    pattern = re.compile(re.escape(separator) if isinstance(separator, str) else separator.pattern)
    parts, start, depth, quote, index = [], 0, 0, "", 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"`" or char == "'" and text.find("'", index + 1) > 0 and not (index and text[index - 1].isalnum() and text[index - 1] not in "bfru"):
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif not depth:
            match = pattern.match(text, index)
            if match and match.end() > index:
                parts.append(text[start:index])
                index = start = match.end()
                continue
        index += 1
    parts.append(text[start:])
    return [part.strip() for part in parts]


def arguments(text, at):
    """(the arguments of the call whose bracket stands at `at`, the position behind it). An open call ends with the text."""
    end = closing(text, at)
    inside = text[at + 1:end] if end > 0 else text[at + 1:]
    parts = split(inside)
    return [part for part in parts if part], (end + 1 if end > 0 else len(text))


def statement(lines, number, limit=14):
    """(the statement that starts on this line, the number of its last line)."""
    text, last = strip_comment(lines[number]), number
    while last - number < limit:
        following = lines.get(last + 1)
        if following is None:
            break
        if unbalanced(text):
            text += ("" if text.endswith("(") else " ") + strip_comment(following).strip()
        elif re.match(r"\s*(\.|\?\.|->)\s*[a-zA-Z]", following) or text.rstrip().endswith((".", "\\", "&&", "||", "==", "to", "not_to")) and following.strip():
            text = text.rstrip(" \\") + (" " if not following.lstrip().startswith((".", "->")) else "") + strip_comment(following).strip()
        else:
            break
        last += 1
    return text, last


def strip_comment(text):
    match = re.search(r"\s(//|#(?![\[!{(])\s?)[^\"'`]*$", text)
    return text[:match.start()] if match and text[:match.start()].strip() else text


def unbalanced(text):
    bare_text = re.sub(r"\"(\\.|[^\"\\])*\"|'(\\.|[^'\\])*'|`(\\.|[^`\\])*`", "", text)
    return sum(bare_text.count(c) for c in "([") > sum(bare_text.count(c) for c in ")]")


# --- conditions: `a == b`, `x is not None`, `len(x) > 3` --------------------------------------------------------------

AND = re.compile(r"\s*&&\s*|\s+and\s+")
OR = re.compile(r"\s*\|\|\s*|\s+or\s+")
EQUALITY = re.compile(r"\s*(===?|!==?|=~)\s*|\s+(is\s+not|is|eq|ne)\s+(?=\S)")
ORDER = re.compile(r"\s*(<=|>=|<(?![<\w]*>[(:])|>)\s*")
MEMBER = re.compile(r"\s+(not\s+in|in|instanceof|is\s+a)\s+")
PARTLY = re.compile(r"^(?P<subject>.+?)(\?)?(\.|->)(includes?\??|contains|contains_key|containsKey|has|has_key|starts?_?with\??|startsWith|ends?_?with\??|endsWith|match\??|matches|issubset|issuperset|include\?|hasOwnProperty)\((?P<rest>.*)\)$", re.S)
SEARCHED = re.compile(r"^(re\.(search|match|fullmatch)|strings\.(Contains|HasPrefix|HasSuffix)|str_contains|str_starts_with|in_array|slices\.Contains|bytes\.Contains)\(")
STATE = re.compile(r"^(?P<subject>.+?)\.(is_ok|is_err|is_some|is_none|isPresent|isEmpty|is_empty|empty\?|nil\?|any\?|present\?|blank\?|exists|exist)\(?\)?$")


def condition(text, whole):
    """The claim that a truth value makes, for `assert`, `assertTrue(`, `ok(` and the like."""
    text = text.strip().rstrip(";")
    while text.startswith("(") and closing(text, 0) == len(text) - 1:
        text = text[1:-1].strip()
    if len(split(text, OR)) > 1:
        return Claim(whole, text, PARTIAL if EQUALITY.search(text) else None)
    negated = re.match(r"^(not\s+|!(?!=)\s*)", text)
    if negated:
        inner = condition(text[negated.end():], whole)
        inner.rank = TRUTHY if inner.rank in (TRUTHY, PRESENT, None) else BOUND if inner.rank == EXACT else inner.rank
        inner.expected, inner.operator = "false", "not"
        return inner
    found = operator(text, EQUALITY)
    if found:
        left, sign, right = found
        sign = " ".join(sign.split())
        if re.match(r"typeof\s", left):
            return Claim(whole, left[7:], BOUND, right, "type")
        if LITERAL.match(left) and not LITERAL.match(right):
            left, right = right, left
        if sign in ("!=", "!==", "is not", "ne"):
            return Claim(whole, left, PRESENT if NULLISH.match(right) else BOUND, right, "", "!=")
        if YES.match(right):
            inner = condition(left, whole)
            return Claim(whole, left, TRUTHY, right) if inner.rank in (TRUTHY, None) else inner
        return Claim(whole, left, PARTIAL if sign == "=~" else EXACT, right, "", "==")
    found = operator(text, ORDER)
    if found:
        left, sign, right = found
        if LITERAL.match(left) and not LITERAL.match(right):
            left, right, sign = right, left, sign.translate(str.maketrans("<>", "><"))
        return Claim(whole, left, BOUND, right, "", sign.strip())
    found = operator(text, MEMBER)
    if found:
        left, sign, right = found
        sign = " ".join(sign.split())
        if sign in ("instanceof", "is a"):
            return Claim(whole, left, BOUND, right, "type")
        one_of = re.match(r"[\[({]", right) or not LITERAL.match(left) and re.match(r"[A-Z_]+$", right)
        return Claim(whole, left if one_of else right, PARTIAL, right if one_of else left, "in", sign)
    match = re.match(r"^(isinstance|issubclass|Array\.isArray|callable|hasattr|is_a|matches!|assert_matches!)\((.*)\)$", text, re.S)
    if match:
        parts = split(match.group(2))
        loose = match.group(1) in ("hasattr", "callable")
        return Claim(whole, parts[0], PRESENT if loose else PARTIAL if match.group(1).endswith("!") else BOUND, parts[1] if len(parts) > 1 else "", "type")
    match = SEARCHED.match(text)
    if match:
        parts, _ = arguments(text, match.end() - 1)
        if len(parts) >= 2:
            subject = parts[1] if match.group(1).startswith(("re.", "in_array")) else parts[0]
            return Claim(whole, subject, PARTIAL, parts[0] if subject == parts[1] else parts[1], "in")
    match = PARTLY.match(text)
    if match and not re.search(r"\s(&&|\|\||and|or)\s", text):
        return Claim(whole, match.group("subject"), PARTIAL, match.group("rest"), "in")
    match = STATE.match(text)
    if match:
        state = text[len(match.group("subject")) + 1:].rstrip("()")
        if state in ("exists", "exist", "any?", "present?"):
            return Claim(whole, match.group("subject"), TRUTHY, "true", state)
        return Claim(whole, match.group("subject"), EXACT if state in ("is_none", "nil?", "isEmpty", "is_empty", "empty?") else PRESENT, "null", state)
    if re.match(r"^(errors\.(Is|As)|reflect\.DeepEqual|cmp\.Equal|bytes\.Equal|proto\.Equal|slices\.Equal|maps\.Equal|np\.(array_equal|allclose)|torch\.equal|Objects\.equals|Arrays\.equals|_\.isEqual)\(", text):
        parts, _ = arguments(text, text.index("("))
        if len(parts) >= 2:
            return Claim(whole, parts[0], EXACT, parts[1])
    match = re.match(r"^(?P<a>.+)\.(equals|equal\?|eq|Equal)\((?P<b>.*)\)$", text, re.S)
    if match:
        a, b = match.group("a"), match.group("b")
        return Claim(whole, *((b, EXACT, a) if LITERAL.match(a) else (a, EXACT, b)))
    return Claim(whole, text, TRUTHY, "true")


def operator(text, pattern):
    """(left, operator, right) at the first operator outside brackets and quotes, or None."""
    parts = split(text, pattern)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    middle = text[text.index(parts[0]) + len(parts[0]):]
    sign = pattern.match(middle)
    return (parts[0], sign.group().strip(), parts[1]) if sign else None


# --- calls: `expect(x).toBe(1)`, `assertEquals(1, x)`, `assert x == 1` ------------------------------------------------

EXPECT = re.compile(r"(?<![\w.$])(?P<head>expect(?:\.(?:soft|poll))?|assertThat|expectThat|Expect|Eventually|Ω|_|verify|verifyThat|Assertions\.assertThat|Truth\.assertThat|assertThatThrownBy|assertThatExceptionOfType|assertThatCode)\s*(?:<[^>()]*>)?\s*(?=[({])")
CHAIN = re.compile(r"\s*(?:!?\??\.|->|\s)\s*(?P<name>[A-Za-z_]\w*[!?]?)(?:\s*(?P<open>\(|<[\w., <>\[\]]+>\s*\(|\{))?")
SHOULD = re.compile(r"(?:\.|->)(?P<name>[sS]hould\w*|must_\w+|wont_\w+)\b")
INFIX = re.compile(r"^(?P<subject>.+?)\s+(?P<name>should\w+)\s+(?P<value>\S.*)$")
CALLED = re.compile(r"(?<![\w$])(?P<owner>(?:[\w$]+(?:\.|->|::))*)(?P<name>[A-Za-z_]\w*)(?P<bang>!)?\s*(?P<open><[^>()]*>\s*\(|\()")
NAMED = re.compile(r"assert|Assert|XCTAssert|ASSERT|EXPECT|REQUIRE|CHECK|TEST_ASSERT|BOOST_(TEST|CHECK|REQUIRE)|refute|debug_assert|prop_assert")
OWNERS = re.compile(r"^(self|this|t|test|tap|a|is|s|suite|pytest|(.*\W)?([aA]ssert(ions?)?|require|must|\w+Assert))$")
EXPECTED_FIRST = {".java", ".kt", ".kts", ".scala", ".go", ".cs", ".php", ".rb", ".dart"}
RUBY_ASSERT = re.compile(r"^\s*(?P<name>(assert|refute)(_\w+)?)[ \t]+(?P<rest>[^=\s].*)$")


SIGNS = {**dict.fromkeys(("greater", "greaterthan", "gt", "above"), ">"), **dict.fromkeys(("greaterequal", "greaterorequal", "greaterthanorequal", "greaterthanorequalto", "gte", "ge", "atleast", "least"), ">="),
         **dict.fromkeys(("less", "lessthan", "lt", "below"), "<"), **dict.fromkeys(("lessequal", "lessorequal", "lessthanorequal", "lessthanorequalto", "lte", "le", "atmost", "most"), "<=")}


def key(name):
    """`assertEquals`, `assert_equal`, `XCTAssertEqual`, and `EXPECT_EQ` give the same kind of word."""
    word = re.sub(r"^(XCTAssert|BOOST_(TEST|CHECK|REQUIRE|WARN)|TEST_ASSERT|EXPECT|ASSERT|REQUIRE|CHECK|TEST|assert|Assert|expect|require|refute|debug_assert|prop_assert|[sS]hould|must|wont|to_have|to_be)(?=[_A-Z]|$)", "", name)
    word = re.sub(r"(Async|_THAT)$", "", word)
    return word.replace("_", "").replace("?", "").replace("!", "").lower()


def rank_of(word, negated, args):
    """(rank, whether the word is a known matcher)."""
    if not negated and re.match(r"^(is|are|does|have|has|to|be|tobe)?not", word) and word not in ("nothrow",):
        inner = re.sub(r"^(is|are|does|have|has|to|be|tobe)?not(to)?(be|have)?", "", word) or word
        rank, known = rank_of(inner, True, args)
        if known:
            return rank, True
    base = word
    for prefix in ("", "be", "tobe", "is", "have", "has", "to", "are"):
        if word.startswith(prefix) and word[len(prefix):] in MATCHERS:
            base = word[len(prefix):] if prefix else word
            break
    if base not in MATCHERS:
        return None, False
    rank = MATCHERS[base]
    if not args and base in ("tomatchinlinesnapshot", "matchinlinesnapshot", "throwserrormatchinginlinesnapshot"):
        rank = PRESENT
    if base in ("property", "haveproperty", "tohaveproperty") and len(args) > 1:
        rank = EXACT
    if negated:
        if EMPTY_KINDS.match(base):
            rank = PRESENT
        elif rank == EXACT:
            rank = PRESENT if args and NULLISH.match(args[0].strip()) else BOUND
        elif base in ("called", "havebeencalled", "tohavebeencalled", "invoked", "error", "haveoccurred", "exist", "exists", "defined", "tobedefined", "present", "tobeinthedocument", "beinthedocument", "tobevisible", "bevisible"):
            rank = EXACT
    return rank, True


def raised(name, generic, args, subject, whole):
    """A claim about an error: the type counts, and so does the message."""
    named = [part for part in ([generic] if generic else []) + args if part and not re.match(r"^\s*(\(|\w+\s*=>|lambda\b|function\b|fn\b|func\b|async\b|\{|\[\s*\]|t$)", part)]
    kinds = [part for part in named if re.match(r"^[\w.:\\]+(\.class|::class(\.java)?)?$", part) and not LITERAL.match(part)]
    broad = [part for part in kinds if ANY_ERROR.match(re.sub(r"(\.class|::class(\.java)?)$", "", part).split(".")[-1].split("\\")[-1])]
    says = any(re.match(r"\s*(match|message|msg)\s*[=:]", part) or re.match(r"\s*[a-z]{0,2}[\"'`/]|\s*%r", part) for part in named) or "Regex" in name or "Matching" in name or "WithMessage" in whole or "withMessage" in whole or "hasMessage" in whole
    level = (len(kinds) > len(broad)) + says
    rank = (PRESENT, PARTIAL, EXACT)[level]
    expected = ", ".join(part for part in named if part not in (subject,))
    return Claim(whole, subject or "error", rank, expected, "raises")


def chained(text, match, whole):
    """`expect(x).not.toBe(1)`, `assertThat(x).isEqualTo(1)`, `expect(x).to eq(1)`, `Expect(x).To(Equal(1))`."""
    at = match.end()
    head = match.group("head")
    if text[at] == "{":
        end = closing(text, at)
        subject, at = text[at + 1:end if end > 0 else len(text)], (end + 1 if end > 0 else len(text))
        args = [subject]
    else:
        args, at = arguments(text, at)
        subject = args[0] if args else ""
    if head.startswith("assertThatExceptionOfType"):
        return raised("throws", subject, [], "", whole), at
    negated, best, start = False, None, at
    if head in ("assertThat", "verifyThat") and len(args) >= 2 and not CHAIN.match(text, at):  # Hamcrest: assertThat(x, is(1))
        inner = re.match(r"(?:\w+\.)*(?P<name>\w+)\s*(?P<open>\()?", args[-1])
        while inner and inner.group("name") in ("is", "not") and re.match(r"\w+\s*\(\s*[a-z]\w*\(", args[-1][inner.start("name"):]):
            negated ^= inner.group("name") == "not"
            args[-1] = args[-1][inner.end():].rstrip(")") + ")"
            inner = re.match(r"(?P<name>\w+)\s*(?P<open>\()?", args[-1])
        if inner:
            values = arguments(args[-1], inner.end() - 1)[0] if inner.group("open") else []
            rank, _ = rank_of(inner.group("name").lower(), negated or inner.group("name") == "not", values)
            return Claim(whole, subject if len(args) == 2 else args[-2], rank, values[0] if values else "", inner.group("name").lower()), at
    if head == "verify":
        times = args[1] if len(args) > 1 else ""
        call = CHAIN.match(text, at)
        values = arguments(text, call.end() - 1)[0] if call and call.group("open") else []
        claim = Claim(whole, subject + ("." + call.group("name") if call else ""), PRESENT if re.search(r"atLeast|atMost", times) else EXACT, ", ".join(values), "verify", times)
        return claim, len(text)
    while True:
        link = CHAIN.match(text, at)
        if not link or link.group("name") in ("and", "or", "if", "unless", "do", "then") and not link.group("open"):
            break
        name, opened = link.group("name"), link.group("open")
        at = link.end()
        values, generic = [], ""
        if opened and opened.endswith("("):
            generic = opened[1:opened.rindex(">")] if opened.startswith("<") else ""
            values, at = arguments(text, at - 1)
        elif opened:
            end = closing(text, at - 1)
            at = end + 1 if end > 0 else len(text)
        word = name.replace("_", "").replace("?", "").lower()
        if name not in ("NotTo", "ToNot", "not_to", "to_not") and word in ("not", "never", "isnot") and not (word == "isnot" and values):
            negated ^= True
        negated ^= name in ("NotTo", "ToNot", "ShouldNot", "not_to", "to_not")
        if name in ("To", "NotTo", "ToNot", "Should", "ShouldNot", "to", "not_to", "to_not") and values and not best:  # Gomega, or RSpec with brackets
            inner = re.match(r"(?P<name>[\w.]+)\s*(?P<open>\()?", values[0])
            if inner:
                word = inner.group("name").split(".")[-1].replace("_", "").lower()
                values = arguments(values[0], inner.end() - 1)[0] if inner.group("open") else []
        if RAISES.match(word):
            if negated:
                best = Claim(whole, subject, None if values else PRESENT, "", "does not throw")
            else:
                rest = values or ([text[at:].strip()] if not opened and text[at:].strip()[:1] not in ("", ".", ")", ";", "}") else [])
                best = raised(name, generic, rest, subject, whole)
            if not re.match(r"\s*(\.|->)", text[at:]):
                break
            continue
        rank, known = rank_of(word, negated, values)
        if known and (word not in ("be", "a", "an", "is", "same", "text", "length", "size", "count", "to", "key", "keys", "in", "match", "error") or values or word == "error"):
            rest = text[at:]
            if not values and not opened and re.match(r"\s+[^\s.;)}]", rest):  # RSpec without brackets: `eq 42`
                values = split(re.split(r"\s+(?:if|unless|do)\s", rest)[0])
                at = len(text)
                rank, _ = rank_of(word, negated, values)
            candidate = Claim(whole, subject, rank, ", ".join(values) if "call" in word or "property" in word else values[0] if values else "", word)
            candidate.operator = "!=" if negated and rank == BOUND else SIGNS.get(re.sub(r"^(to|be|is|has|have)+", "", word), "")
            if word in ("length", "lengthof", "havelength", "tohavelength", "len", "hassize", "size", "havecount", "tohavecount", "count") and candidate.base == candidate.subject:
                candidate.subject += ".length"
            if candidate.expected and CONTAINING.match(candidate.expected):
                candidate.rank = min(PARTIAL, candidate.rank)
            if candidate.expected and re.match(r"\s*(expect\.any(thing)?|kind_of|instance_of)\(", candidate.expected) and rank == EXACT and "call" not in word:
                candidate.rank = PRESENT if "anything" in candidate.expected else BOUND
            if rank == EXACT and YES.match(candidate.expected) or word in ("true", "betrue", "tobetrue", "istrue", "false", "befalse", "isfalse", "tobefalse", "truthy", "tobetruthy", "betruthy", "falsy", "tobefalsy", "ok"):
                inner = condition(subject, whole)
                yes = bool(re.search(r"false|falsy", word + candidate.expected, re.I)) == negated
                candidate = inner if yes and inner.rank not in (TRUTHY, None) else Claim(whole, subject, TRUTHY, "true" if yes else "false")
            if best is None or (candidate.rank or 0) > (best.rank or 0):
                best = candidate
        elif re.match(r"\s*==\s*", text[at:]) and not known:
            break
        if not CHAIN.match(text, at):
            break
    tail = re.match(r"\s*(==|!=|>=|<=|>|<)\s*(\S.*)$", text[at:])
    if best is None and tail:  # x.should == 1, expect(x).to be > 1
        best = Claim(whole, subject, {"==": EXACT, "!=": BOUND}.get(tail.group(1), BOUND), tail.group(2), "", tail.group(1))
        at = len(text)
    if best is None:
        best = Claim(whole, subject, None, "", text[start:at].strip())
    return best, at


def call_claim(text, match, whole, suffix):
    """`assertEquals(1, x)`, `assert.equal(x, 1)`, `Assert.That(x, Is.EqualTo(1))`, `assert_eq!(a, b)`, `EXPECT_EQ(a, b)`."""
    name, owner = match.group("name"), match.group("owner").rstrip(".->:")
    generic = match.group("open")[1:].rsplit(">", 1)[0] if match.group("open").startswith("<") else ""
    args, at = arguments(text, match.end() - 1)
    if suffix == ".go" and args and re.fullmatch(r"\w*[tT]|t\.\w+|GinkgoT\(\)|s\.T\(\)|suite\.T\(\)", args[0]):
        args = args[1:]
    word = key(name)
    if RAISES.match(word) or word in ("warns", "raisesregex", "raisesmessage"):
        if suffix == ".java" and args and not args[0].endswith(".class"):
            args = args[1:]
        return raised(name, generic, args, "", whole), at
    if word == "that" and len(args) >= 2:  # NUnit
        chain = args[1]
        negated = bool(re.search(r"\b(Not|No)\b", chain))
        last = re.findall(r"\.(\w+)", chain)
        rank, _ = rank_of(last[-1].lower(), negated, ["x"]) if last else (None, False)
        for part in last:
            found, known = rank_of(part.lower(), negated, ["x"])
            if known and part not in ("Not", "And", "Length", "Count", "Property"):
                rank = found
                break
        if "Throws" in chain:
            return raised("throws", (re.search(r"TypeOf<([\w.]+)>|InstanceOf<([\w.]+)>|Throws\.(\w+Exception)", chain) or [""])[0].split("<")[-1].rstrip(">"), [], args[0], whole), at
        if not re.match(r"\s*(Is|Has|Does|Contains|Throws|Iz|Constraint)\b", chain):
            return condition(args[0], whole), at
        value = re.search(r"\((.*)\)", chain, re.S)
        return Claim(whole, args[0] + (".length" if re.search(r"Has\.(Length|Count)|\.(Length|Count)\.", chain) else ""), rank, value.group(1) if value else "", chain.split("(")[0]), at
    if word in ("", "that", "ok", "true", "istrue", "t", "truthy", "message", "assert", "test", "false", "isfalse", "f", "falsy", "not", "bool") and args:
        inner = condition(args[0], whole)
        if word in ("false", "isfalse", "f", "falsy", "not") or name.startswith("refute"):
            inner = condition("!(" + args[0] + ")", whole)
        return inner, at
    if name.startswith("refute"):
        rank, known = rank_of(word, True, args)
    else:
        rank, known = rank_of(word, False, args)
    if not known or not args:
        subject = owner if re.search(r"called", word) else args[0] if args else ""
        if "called" in word:
            rank, _ = rank_of({"calledonce": "calledonce", "any call": "calledwith"}.get(word, word), False, args)
        return Claim(whole, subject, rank, ", ".join(args), word), at
    if "call" in word:
        return Claim(whole, owner, rank, ", ".join(args), word), at
    if len(args) == 1:
        return Claim(whole, args[0], rank, "null" if rank == EXACT else "", word), at
    first, second = args[0], args[1]
    one_sided = word in ("isinstance", "instanceof", "isinstanceof", "istype", "length", "lengthof", "len", "haskey", "error", "errorcontains", "equalerror", "erroris", "nil", "null")
    if one_sided:
        flip = suffix in (".php", ".cs", ".java", ".kt") or suffix == ".rb"
    elif rank == PARTIAL:  # in: assertIn("x", text), Contains(text, "x")
        flip = word == "in" or suffix in (".php", ".cs", ".java")
    elif word in ("greater", "greaterequal", "less", "lessequal", "greaterorequal", "lessorequal", "greaterthan", "lessthan", "gt", "ge", "lt", "le", "gte", "lte"):
        flip = bool(LITERAL.match(first)) and not LITERAL.match(second)
    elif LITERAL.match(first) != LITERAL.match(second) and bool(LITERAL.match(first)) != bool(LITERAL.match(second)):
        flip = bool(LITERAL.match(first))
    else:
        flip = suffix in EXPECTED_FIRST
    subject, expected = (second, first) if flip else (first, second)
    if word in ("length", "lengthof", "len", "count") and rank == EXACT:
        subject += ".length"
    if rank == EXACT and YES.match(expected):
        inner = condition(subject, whole)
        return (inner if inner.rank not in (TRUTHY, None) and expected.lower() == "true" else Claim(whole, subject, TRUTHY, expected.lower())), at
    return Claim(whole, subject, rank, expected, word, "!=" if rank == BOUND and re.match(r"(are)?not", word) else SIGNS.get(word, "")), at


def claims(text, suffix):
    """Every claim of one statement. A compound condition gives one claim for each part."""
    text = text.strip()
    found, at = [], 0
    if suffix in (".py", ".rs", ".java", ".kt", ".swift", ".gd", ".rb", ".zig", ".sol", ".ex", ".exs", ".jl", ".dart", ".c", ".cc", ".cpp"):
        plain = re.match(r"^(?:\}?\s*)(?:assert|@test)\s+(?P<rest>\S.*)$", text, re.S) if suffix != ".rs" else None
        if plain:
            rest = split(re.sub(r"\s#\s.*$", "", plain.group("rest")).rstrip(";"), ",")[0] if suffix != ".java" else split(plain.group("rest").rstrip(";"), ":")[0]
            parts = split(rest, AND)
            return [condition(part, part if len(parts) > 1 else text) for part in parts]
    if suffix == ".rb":
        match = RUBY_ASSERT.match(text)
        if match:
            values = re.split(r"\s+(?:if|unless)\s", match.group("rest"))[0]
            text = match.group("name") + "(" + values + ")" if not values.startswith("{") else text
    for _ in range(40):
        first, second = EXPECT.search(text, at), CALLED.search(text, at)
        while second and not accepted(text, second, suffix):
            second = CALLED.search(text, second.end())
        if first and (not second or first.start() <= second.start()):
            claim, at = chained(text, first, text)
        elif second:
            word = key(second.group("name"))
            args, end = arguments(text, second.end() - 1)
            parts = split(args[0], AND) if args and word in ("", "ok", "true", "istrue", "t", "truthy", "that") and len(args) < 3 else []
            if len(parts) > 1:
                found += [condition(part, part) for part in parts]
                at = end
                continue
            claim, at = call_claim(text, second, text, suffix)
        else:
            break
        if claim.rank is not None or claim.subject:
            found.append(claim)
        at = max(at, 1)
    if not found:
        match = SHOULD.search(text)
        if match:  # x.Should().Be(1), x.should.equal(1), x.ShouldBe(1), x.must_equal 1
            word, subject = match.group("name"), text[:match.start()]
            if key(word):
                values = split(text[match.end():].strip().removeprefix("(").rstrip(";").removesuffix(")"))
                values = [value for value in values if value]
                rank, _ = rank_of(key(word), word.startswith("wont"), values)
                found.append(Claim(text, subject, rank, values[0] if values else "", key(word)))
            else:
                fake = re.match(r"(?P<head>x)", "x")
                rest = text[match.end():]
                rest = rest[2:] if rest.startswith("()") else rest
                found.append(chained(f"x({subject}){rest}", fake, text)[0])
        else:
            match = INFIX.match(text) if suffix in (".kt", ".scala", ".groovy") else None
            if match:
                rank, _ = rank_of(key(match.group("name")), False, [match.group("value")])
                found.append(Claim(text, match.group("subject"), rank, match.group("value"), key(match.group("name"))))
    return found


def accepted(text, match, suffix):
    """Whether a call such as `is(a, b)` or `foo.ok(x)` is an assertion and not an ordinary method."""
    owner, name = match.group("owner").rstrip(".->:"), match.group("name")
    if NAMED.match(name):
        return not re.match(r"(assertion|assertThat$|CHECKSUM)", name, re.I)
    if name.startswith("expect"):
        return suffix in (".r", ".zig") and name != "expect" or suffix in (".zig", ".dart")
    if name == "require":
        return suffix == ".sol"
    word = key(name)
    return bool(owner and OWNERS.match(owner)) and (word in MATCHERS or bool(RAISES.match(word)) or word in ("that", "true", "false") or word.removeprefix("not") in MATCHERS)


# --- Go without a library: `if got != 5 { t.Errorf(...) }` ------------------------------------------------------------

GO_IF = re.compile(r"^\s*(?:\}\s*else\s+)?if\s+(?:(?P<init>[^;{]*);\s*)?(?P<test>.+?)\s*\{\s*$")


def failing_if(header, whole):
    """The claim of a branch that fails the test: it insists on the opposite of its condition."""
    match = GO_IF.match(header) or re.match(r"^\s*case\s+(?P<test>[^,]+):\s*$", header)
    if not match:
        return []
    found = []
    for part in split(match.group("test"), OR):
        inner = condition(part, whole)
        if inner.operator == "!=":
            inner.rank, inner.operator = EXACT, "=="
        elif inner.operator == "==":
            inner.rank, inner.operator = PRESENT if NULLISH.match(inner.expected) else BOUND, "!="
        elif inner.operator == "not":
            inner = condition(re.sub(r"^\s*!\s*", "", part), whole)
        elif inner.rank == BOUND and inner.operator in ("<", "<=", ">", ">="):
            inner.operator = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[inner.operator]
        elif inner.rank == PARTIAL:
            inner.operator = "not in"
        found.append(inner)
    return found


# --- comparing --------------------------------------------------------------------------------------------------------

def called(text):
    """Names of functions that a text calls, without those that every test uses."""
    text = re.sub(r"\"(\\.|[^\"\\])*\"|'(\\.|[^'\\])*'|`(\\.|[^`\\])*`", '""', text)
    return {name for name in re.findall(r"([A-Za-z_]\w*[!?]?)\s*(?:<[\w, .<>]+>)?\(", text) if name.lower() not in GENERIC and len(name) > 1 and not re.match(r"(assert|expect|to(Be|Equal|Have|Contain|Match|Throw|Strict|Resolve|Reject)|should|have_|be_)", name)}


def as_good_as_deleted(old, new):
    """An exact check that now accepts nearly every value, such as `toBe(42)` that became `toBeTruthy()` or `> 0`."""
    if old.rank < PARTIAL or old.matcher == "raises" or new.matcher in ("error", "iserror", "haveoccurred"):
        return False
    return new.rank <= TRUTHY or new.rank == BOUND and new.operator in ("!=", ">", ">=") and bool(re.match(r"(0|-1|null|None|nil|undefined|\"\"|'')$", new.expected))


def fields(text):
    return set(re.findall(r"\w+", text))


def contradicts(old, new):
    """True when the value that `old` demanded would fail `new`: the expected behavior changed, the check did not get weaker."""
    nothing = old.matcher != "raises" and (EMPTYISH.match(old.expected) or EMPTY_KINDS.match(old.matcher)) and old.rank in (EXACT, TRUTHY) and old.operator != "not"
    if nothing and new.rank == PRESENT and ANY_VALUE.match(new.operator + new.matcher):  # 0, false, and [] are defined
        return bool(NULLISH.match(old.expected) or NULL_KINDS.match(old.matcher))
    if nothing and new.rank == TRUTHY and old.expected in ("[]", "{}") and re.search(r"[bB]e_?[tT]ruthy", new.text):
        return False  # an empty list is true in JavaScript and Ruby
    if nothing and (new.rank == PRESENT or new.rank == TRUTHY and new.expected == "true"):
        return True
    if old.rank != EXACT or new.rank != BOUND:
        return False
    if new.operator == "!=" or not new.operator and new.matcher not in ("type",):
        return squash_value(old.expected) == squash_value(new.expected) or bool(nothing and EMPTYISH.match(new.expected))
    value = "0" if nothing else old.expected
    if value == new.expected:
        return new.operator in ("<", ">")
    if not NUMBER.match(value) or not NUMBER.match(new.expected):
        return False
    before, limit = float(value.replace("_", "")), float(new.expected.replace("_", ""))
    return not {">": before > limit, ">=": before >= limit, "<": before < limit, "<=": before <= limit}.get(new.operator, True)


def squash_value(text):
    return re.sub(r"\s+", "", re.sub(r"['`]", '"', text))


def loosened(old, new):
    """Why `new` proves less than `old`, or an empty string. Both are about the same subject."""
    if old.rank is None or new.rank is None or contradicts(old, new):
        return ""
    if new.rank < old.rank:
        if new.rank == TRUTHY and new.expected == "false" and EMPTYISH.match(old.expected or "0"):
            return ""  # `x == []` and `not x`
        if old.rank == TRUTHY and new.subject != old.subject and not old.expected == "true":
            return ""
        if new.rank == PARTIAL and "object" in new.matcher and fields(old.expected) < fields(new.expected):
            return ""  # `toEqual({ a })` became `toMatchObject({ a, b })`
        if old.matcher == "raises":
            return "any error passes now, even a typo in the test" if new.rank == PRESENT else "the error is described less exactly than before"
        if new.matcher in ("snapshot", "matchsnapshot", "tomatchsnapshot"):
            return "a recorded snapshot replaces the value that the test spelled out"
        return f"this used to check {CHECKS[old.rank]} and now only checks {CHECKS[new.rank]}"
    if new.rank > old.rank:
        return ""
    if new.wildcards > old.wildcards and new.matcher == old.matcher:
        return "a part of the expected value now accepts anything"
    if old.subject != new.subject:
        return ""
    if old.rank == BOUND and old.operator == new.operator and NUMBER.match(old.expected) and NUMBER.match(new.expected):
        before, after = float(old.expected.replace("_", "")), float(new.expected.replace("_", ""))
        if after < before and old.operator in (">", ">=") or after > before and old.operator in ("<", "<="):
            return f"the limit went from {old.expected} to {new.expected}"
    if old.rank == PARTIAL and old.matcher == new.matcher and LITERAL.match(old.expected) and LITERAL.match(new.expected):
        before, after = old.expected.strip("'\"`"), new.expected.strip("'\"`")
        if after != before and after in before and len(after) <= 0.7 * len(before):
            return "the text that has to be there is shorter than before"
    return ""
