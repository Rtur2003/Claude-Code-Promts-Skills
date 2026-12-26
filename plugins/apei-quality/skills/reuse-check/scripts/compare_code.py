"""Compares two files or folders function by function, for `find_reuse.py --compare A B`.

It answers what someone has to know before two nearly equal modules become one: which functions are the same,
which are the same apart from a word (`order` here, `invoice` there), which differ and in what lines, and what
exists on one side only. Comments, docstrings, and layout do not count. Standard library only, runs nothing.
"""

import ast
import difflib
import re
from collections import Counter, namedtuple

from apei_code import KEYWORDS, TEST_PATH, is_generated, language_of, tokenize
from apei_report import json_text, mask, one_line, read_text, say, walk

Part = namedtuple("Part", "file owner name line end tokens")
Pair = namedtuple("Pair", "left right status share notes")  # share: how much of the code is equal, 0 to 1
FAMILY = {"ts": "js", "c": "cpp"}
PIECE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+")
STATUSES = ("equal", "other local names", "different in places", "different code")
MOST_LINES = 2500  # longer functions are compared line by line only


# --- reading -------------------------------------------------------------------------------------------

def read_side(given, report, definitions, without_imports):
    """({short file name: language}, [Part], [Part of the code outside functions]) for a file or a folder."""
    names = [given.name] if given.is_file() else walk(given)
    folder = given.parent if given.is_file() else given
    files, parts, rest = {}, [], []
    for name in names:
        lang = language_of(name)
        if not lang or not given.is_file() and (TEST_PATH.search(name) or name.endswith((".d.ts", ".pyi"))):
            continue
        text = read_text(folder / name, 2_000_000)
        if text is None or not given.is_file() and is_generated(name, text):
            if text is None:
                report.skip((folder / name).as_posix(), "not readable as text, or larger than 2 MB")
            continue
        found = definitions(text, lang)
        if found is None:
            report.skip((folder / name).as_posix(), "could not be parsed")
            continue
        files[name] = FAMILY.get(lang, lang)
        tokens = without_docstrings(tokenize(text, lang)) if lang == "python" else tokenize(text, lang)
        covered = set()
        for item, first, last in extents(text, lang, tokens, found):
            covered.update(range(first, last + 1))
            body = tokens[first:last + 1]
            parts.append(Part(name, item.owner, item.name, body[0].line, body[-1].line + body[-1].text.count("\n"), body))
        outside = [t for index, t in enumerate(tokens) if index not in covered]
        rest.append(Part(name, "", "", 0, 0, without_imports(outside, lang)))
    return files, parts, rest


def without_docstrings(tokens):
    return [t for i, t in enumerate(tokens) if not (t.kind == "string" and i + 1 < len(tokens) and tokens[i + 1].line > t.line and (not i or tokens[i - 1].text == ":"))]


def extents(text, lang, tokens, found):
    """(definition, index of its first token, index of its last token), without functions inside functions."""
    functions = [d for d in found if d.kind == "function" and d.owner != "?"]
    by_place = {}
    for index, token in enumerate(tokens):
        by_place.setdefault((token.line, token.text), index)
    last_lines = {}
    if lang == "python":
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                last_lines[node.lineno, node.name] = node.end_lineno
    elif lang == "ruby":
        rows = text.split("\n")
        for item in functions:
            indent = re.match(r"\s*", rows[item.line - 1]).group()
            last_lines[item.line, item.name] = next((n for n in range(item.line, len(rows)) if re.match(re.escape(indent) + r"end\b", rows[n])), item.line - 1) + 1
    reached = -1
    for item in sorted(functions, key=lambda d: d.line):
        at = by_place.get((item.line, item.name))
        if at is None or at <= reached:
            continue
        first = at
        while first > reached + 1 and tokens[first - 1].line == tokens[at].line and tokens[first - 1].text not in (";", "{", "}"):
            first -= 1
        if last_lines:
            limit, last = last_lines.get((item.line, item.name), item.line), at
            while last + 1 < len(tokens) and tokens[last + 1].line <= limit:
                last += 1
        else:
            last = end_of_body(tokens, at)
        reached = last
        yield item, first, last


def end_of_body(tokens, at):
    """The closing bracket of the body, or the end of an expression such as `= x + 1` or `=> a * b`."""
    depth, body = 0, False
    for index in range(at + 1, len(tokens)):
        text = tokens[index].text
        if text in ("(", "[", "{"):
            depth += 1
            body = body or text == "{" and depth == 1 and tokens[index - 1].text != ":"
        elif text in (")", "]", "}"):
            depth -= 1
            if depth < 0:
                return index - 1
            if text == "}" and not depth and body:
                return index
        elif not depth and text == ";":
            return index
        elif not depth and index + 1 < len(tokens) and tokens[index + 1].line > tokens[index].line and tokens[index].kind != "op" \
                and tokens[index + 1].text not in ("{", "=", "=>", ":", ".", "?.", "+", "-", "*", "&&", "||", "?", "->", "where", "throws"):
            return index
    return len(tokens) - 1


# --- the word that differs ------------------------------------------------------------------------------

def words(name):
    return [w.lower() for w in PIECE.findall(name)]


def differing_word(one, two):
    """("order", "invoice") for OrderService and InvoiceService, None when more than one word differs."""
    a, b = words(one), words(two)
    if not a or len(a) != len(b):
        return None
    pairs = [(x, y) for x, y in zip(a, b) if x != y]
    if len(set(pairs)) != 1 or not all(w.isalpha() and len(w) > 1 for w in pairs[0]):
        return None
    one, two = pairs[0]
    return (singular(one), singular(two)) if singular(one) != one and singular(two) != two else (one, two)


def singular(word):
    return word[:-3] + "y" if word.endswith("ies") and len(word) > 4 else word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word


def plural(word):
    return word[:-1] + "ies" if re.search(r"[^aeiou]y$", word) else word + "es" if re.search(r"(?:s|x|ch|sh)$", word) else word + "s"


def replacer(terms):
    """A function that replaces whole words inside names and texts and keeps upper and lower case:
    `newOrders` and `NEW_ORDER` change, `reorder` and `border` do not."""
    table = {}
    for one, two in terms:
        table.update({one: two, plural(one): plural(two)})
    if not table:
        return lambda text: text
    pattern = re.compile("(?:" + "|".join(sorted(map(re.escape, table), key=len, reverse=True)) + ")(?-i:(?![a-z]))", re.I)

    def swap(match):
        piece, text = match.group(), match.string
        before = text[match.start() - 1:match.start()]
        if before.isalpha() and (piece[0].islower() or piece.isupper()):
            return piece
        rest = piece[-1] if piece[-1].isupper() and not piece.isupper() and piece[:-1].lower() in table else ""  # the S of OrderSKU
        piece = piece[:len(piece) - len(rest)]
        new = table[piece.lower()]
        return (new.upper() if piece.isupper() else new[0].upper() + new[1:] if piece[0].isupper() else new) + rest
    return lambda text: pattern.sub(swap, text)


def find_terms(left_names, right_names, left_tokens, right_tokens):
    """Word pairs that turn names of one side into names of the other, best first, at most three."""
    votes = Counter()
    for index, (some, others) in enumerate(zip(left_names, right_names)):
        others = set(others)
        for one in {n for n in some if n not in others}:
            candidates = {differing_word(one, two) for two in others if two not in some}
            for pair in candidates - {None}:
                votes[pair] += 1 if index else 5  # the first group holds the names that were given on the command line
    chosen, here, there = [], {t for t in left_tokens}, {t for t in right_tokens}
    for (one, two), _ in sorted(votes.items(), key=lambda v: (-v[1], v[0]))[:20]:
        if any(one in pair or two in pair for pair in chosen) or len(chosen) == 3:
            continue
        before, after = replacer(chosen), replacer([*chosen, (one, two)])
        gained = len({after(t) for t in here} & there) - len({before(t) for t in here} & there)
        if gained >= 2 or gained == 1 and not chosen and len(here) < 60:
            chosen.append((one, two))
    return chosen


# --- one pair -------------------------------------------------------------------------------------------

def texts_of(part, rename=None):
    return [rename(t.text) if rename and (t.kind in ("name", "string")) and t.text not in KEYWORDS else t.text for t in part.tokens]


def judge(left, right, rename, sources, most):
    """What the pair is, how much is equal, and the lines or names that a person has to look at."""
    one, two = texts_of(left, rename), texts_of(right)
    if one == two:
        return Pair(left, right, STATUSES[0], 1.0, [])
    skip = names_of(left, right)
    if [t for i, t in enumerate(one) if i != skip[0]] == [t for i, t in enumerate(two) if i != skip[1]]:
        return Pair(left, right, STATUSES[0], 1.0, [])
    kinds = lambda part: [(t.kind, t.text if t.kind == "op" or t.text in KEYWORDS else "") for t in part.tokens]
    if kinds(left) == kinds(right):
        swaps, plain = {}, True
        for index, (a, b) in enumerate(zip(one, two)):
            if left.tokens[index].kind != "name" or left.tokens[index].text in KEYWORDS:
                plain = plain and a == b
            else:
                swaps.setdefault(a, set()).add(b)
        changed = {a: next(iter(b)) for a, b in swaps.items() if b != {a}}
        targets = [next(iter(b)) for b in swaps.values() if len(b) == 1]
        if plain and all(len(b) == 1 for b in swaps.values()) and len(set(targets)) == len(targets) and all(is_local(left, name, rename) for name in changed):
            return Pair(left, right, STATUSES[1], 1.0, [f"{a} -> {b}" for a, b in changed.items()][:8])
    if len(one) <= MOST_LINES and len(two) <= MOST_LINES:
        share = difflib.SequenceMatcher(None, one, two, autojunk=False).ratio() if len(one) * len(two) < 1_500_000 else difflib.SequenceMatcher(None, one, two).ratio()
    else:
        share = difflib.SequenceMatcher(None, rows_of(left, rename), rows_of(right, None), autojunk=False).ratio()
    if share < 0.5:
        return Pair(left, right, STATUSES[3], share, [])
    return Pair(left, right, STATUSES[2], share, line_differences(left, right, rename, sources, most))


def names_of(left, right):
    """Where the name of each function stands among its tokens; that it differs is shown by the heading."""
    return tuple(next((i for i, t in enumerate(p.tokens) if t.text == p.name), -1) for p in (left, right))


def is_local(part, name, rename):
    """A parameter or variable of this function: never called, never read from another object, never typed as a class."""
    places = [i for i, t in enumerate(part.tokens) if t.kind == "name" and rename(t.text) == name]
    after = lambda i: part.tokens[i + 1].text if i + 1 < len(part.tokens) else ""
    return all(after(i) != "(" and (not i or part.tokens[i - 1].text not in (".", "?.", "->", "::", "&.")) for i in places) and \
        any(after(i) in ("=", ":=", ",", ")", ":", "in", "of") or i and part.tokens[i - 1].text in ("const", "let", "var", "val", "for", "(", ",") for i in places) and not name[:1].isupper()


def rows_of(part, rename):
    rows = {}
    for token, text in zip(part.tokens, texts_of(part, rename)):
        rows.setdefault(token.line, []).append(text)
    return [" ".join(row) for row in rows.values()]


def line_differences(left, right, rename, sources, most):
    """["- 12: ...", "+ 14: ..."] for the lines whose code differs."""
    numbers = [sorted({t.line for t in p.tokens}) for p in (left, right)]
    rows, notes = [rows_of(left, rename), rows_of(right, None)], []
    for kind, a, b, c, d in difflib.SequenceMatcher(None, *rows, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        for mark, part, side, first, last in (("-", left, 0, a, b), ("+", right, 1, c, d)):
            for number in numbers[side][first:last]:
                line = sources[side][part.file][number - 1].strip()
                if line.strip("{}()[];, ") and line != "end":
                    notes.append(f"{mark} {number}: {one_line(line, 150)}")
    if most and len(notes) > most:
        notes = notes[:most] + [f"... and {len(notes) - most} more lines; --limit 0 shows them"]
    return notes


# --- finding the pairs ----------------------------------------------------------------------------------

def shingles(part, rename):
    shape = [t.text if t.kind == "op" or t.text in KEYWORDS else "x" if t.kind == "name" else "0" for t in part.tokens]
    real = texts_of(part, rename)
    return {("shape", *shape[i:i + 8]) for i in range(len(shape) - 7)} | {("text", *real[i:i + 4]) for i in range(len(real) - 3)}


def pair_up(left, right, rename):
    """[(index left, index right)]: equal names first, then the most similar bodies."""
    pairs, free = [], set(range(len(right)))
    by_name = {}
    for index, part in enumerate(right):
        by_name.setdefault(part.name, []).append(index)
    for index, part in enumerate(left):
        options = [i for i in by_name.get(rename(part.name), by_name.get(part.name, [])) if i in free]
        if options:
            best = min(options, key=lambda i: (right[i].owner != rename(part.owner), right[i].file != rename(part.file), abs(len(right[i].tokens) - len(part.tokens)), i))
            pairs.append((index, best))
            free.discard(best)
    open_left = [i for i in range(len(left)) if i not in {a for a, _ in pairs}]
    where, sizes, scores = {}, {}, Counter()
    for index in free:
        found = shingles(right[index], None)
        sizes[index] = len(found)
        for shingle in found:
            where.setdefault(shingle, []).append(index)
    for index in open_left:
        if len(left[index].tokens) < 25:
            continue
        mine, hits = shingles(left[index], rename), Counter()
        for shingle in mine:
            places = where.get(shingle, ())
            if len(places) <= 30:
                hits.update(places)
        for other, number in hits.items():
            scores[index, other] = 2 * number / (len(mine) + sizes[other])
    taken = set()
    for (index, other), score in sorted(scores.items(), key=lambda s: (-s[1], s[0])):
        if score >= 0.6 and index not in taken and other in free:
            pairs.append((index, other))
            taken.add(index)
            free.discard(other)
    return sorted(pairs), sorted(free)


# --- the answer -----------------------------------------------------------------------------------------

def compare(one, two, args, report, definitions, without_imports):
    """Prints the comparison and returns the exit code."""
    sides = [read_side(given, report, definitions, without_imports) for given in (one, two)]
    for given, (files, _, _) in zip((one, two), sides):
        if not files:
            report.skip(given.as_posix(), "no source file in a language this script knows")
    (files_a, left, rest_a), (files_b, right, rest_b) = sides
    if files_a and files_b and not set(files_a.values()) & set(files_b.values()):
        report.skip(f"{one.as_posix()} and {two.as_posix()}", "written in different languages, so their code cannot be compared")
    if report.incomplete and not (files_a and files_b and set(files_a.values()) & set(files_b.values())):
        return report.finish(args)
    base = [given.parent if given.is_file() else given for given in (one, two)]
    sources = [{name: (read_text(folder / name) or "").split("\n") for name in files} for folder, files in zip(base, (files_a, files_b))]
    if args.rename:
        terms = [tuple(w.lower() for w in given.split("=", 1)) for given in args.rename]
    else:
        stem = lambda name: name.rsplit("/", 1)[-1].split(".")[0]
        tokens = [{t.text for p in [*parts, *rest] for t in p.tokens if t.kind == "name" and t.text not in KEYWORDS} for _, parts, rest in sides]
        groups = [([one.stem], [two.stem])] + ([([stem(f) for f in files_a], [stem(f) for f in files_b])] if one.is_dir() else [])
        groups.append((sorted({p.owner for p in left if p.owner}), sorted({p.owner for p in right if p.owner})))
        groups.append((sorted({p.name for p in left})[:400], sorted({p.name for p in right})[:400]))
        terms = find_terms([g[0] for g in groups], [g[1] for g in groups], *tokens)
    rename = replacer(terms)
    indexes, only_right = pair_up(left, right, rename)
    most = args.limit
    pairs = [judge(left[a], right[b], rename, sources, most) for a, b in indexes]
    matched = {a for a, _ in indexes}
    only_left = [p for i, p in enumerate(left) if i not in matched]
    only_right = [right[i] for i in only_right]
    outside = outside_functions(rest_a, rest_b, rename, sources, most)
    pairs = depends_on(pairs, outside, rename)
    if args.format == "json":
        print_json(one, two, terms, pairs, only_left, only_right, outside, report)
    else:
        print_text(one, two, terms, left, right, pairs, only_left, only_right, outside, report)
    return 2 if report.incomplete else 0


def depends_on(pairs, outside, rename):
    """An equal function is not equal in effect when it reads a constant or calls a function that differs."""
    unequal = {p.right.name for p in pairs if p.status in STATUSES[2:]}
    set_here = [set(), set()]
    for mark, _, _, line in outside[1]:
        found = re.match(r"\W*(?:(?:export|public|private|protected|internal|static|final|readonly|const|let|var|val|int|long|double|float|bool|boolean|string|String|BigDecimal|decimal)\s+)*([A-Za-z_$][\w$]*)\s*(?::[^=]*)?(?::?=[^=>]|:)", line)
        if found:
            set_here[mark == "+"].add(rename(found.group(1)) if mark == "-" else found.group(1))
    unequal |= set_here[0] & set_here[1]
    result = []
    for p in pairs:
        used = sorted({t.text for t in p.right.tokens if t.kind == "name"} & unequal - {p.right.name})
        if used and p.status in STATUSES[:2]:
            p = p._replace(notes=[*p.notes, "but it uses " + ", ".join(f"`{u}`" for u in used[:4]) + (", which differs" if len(used) == 1 else ", which differ") + " between the two sides"])
        result.append(p)
    return result


def outside_functions(rest_a, rest_b, rename, sources, most):
    """Constants, fields, and settings: the lines outside functions that only one side has."""
    rows = []
    for side, parts, change in ((0, rest_a, rename), (1, rest_b, None)):
        found = {}
        for part in parts:
            for row, number in zip(rows_of(part, change), sorted({t.line for t in part.tokens})):
                if re.search(r"\w", row) and not re.match(r"(?:import|from|package|using|use|require|namespace|class|end)\b|export \{", row):
                    found.setdefault(row, (part.file, number))
        rows.append(found)
    notes = []
    for mark, side, other in (("-", 0, 1), ("+", 1, 0)):
        notes += [(mark, file, number, one_line(sources[side][file][number - 1], 150)) for row, (file, number) in rows[side].items() if row not in rows[other]]
    return len(rows[0].keys() & rows[1].keys()), notes


def label(part):
    return f"{part.owner}.{part.name}" if part.owner else part.name


def place(part):
    return f"{part.file}:{part.line}-{part.end}"


HEADINGS = {
    "equal": "EQUAL: candidates for one shared place",
    "other local names": "SAME CODE, OTHER VARIABLE NAMES: candidates too",
    "different in places": "DIFFERENT IN PLACES: decide for every line whether it is meant",
    "different code": "SAME NAME, DIFFERENT CODE: do not merge because of the name",
}


def print_text(one, two, terms, left, right, pairs, only_left, only_right, outside, report):
    numbers = Counter(p.status for p in pairs)
    out = [f"{one.as_posix()} has {len(left)} functions, {two.as_posix()} has {len(right)}: {numbers['equal']} equal, {numbers['other local names']} equal but for variable names, "
           f"{numbers['different in places']} different in places, {numbers['different code']} different under the same name, {len(only_left)} only in the first, {len(only_right)} only in the second."]
    if terms:
        out.append("Read as the same word: " + ", ".join(f"`{a}` and `{b}`" for a, b in terms) + ". Differences in these words are not listed.")
    for status in STATUSES:
        chosen = [p for p in pairs if p.status == status]
        if chosen:
            out += ["", HEADINGS[status]]
        for p in sorted(chosen, key=lambda p: (p.left.file, p.left.line)):
            name = label(p.left) if label(p.left) == label(p.right) else f"{label(p.left)} / {label(p.right)}"
            out.append(f"  {name}  {place(p.left)}  {place(p.right)}" + (f"  {min(99, int(100 * p.share))}% equal" if p.share < 1 else ""))
            out += [f"      {note}" for note in p.notes]
    for given, parts in ((one, only_left), (two, only_right)):
        if parts:
            out += ["", f"ONLY IN {given.as_posix()}"] + [f"  {label(p)}  {place(p)}" for p in parts]
    same, notes = outside
    if notes:
        limit = report.limit * 2 if report.limit else len(notes)
        out += ["", f"OUTSIDE FUNCTIONS (constants, fields, settings): {same} lines equal, these are on one side only"]
        out += [f"  {mark} {file}:{number}: {line}" for mark, file, number, line in notes[:limit]]
        out += [f"  ... and {len(notes) - limit} more; --limit 0 shows them"] if len(notes) > limit else []
    if report.skipped:
        out += ["", "NOT CHECKED:"] + [f"  {s['path']}: {s['reason']}" for s in report.skipped]
    say("\n".join(out))


def print_json(one, two, terms, pairs, only_left, only_right, outside, report):
    show = lambda p: {"name": label(p), "file": p.file, "line": p.line, "end": p.end}
    print(json_text({
        "tool": "reuse-check", "mode": "compare", "left": one.as_posix(), "right": two.as_posix(), "same_word": [list(t) for t in terms],
        "pairs": [{"status": p.status, "share": round(p.share, 3), "left": show(p.left), "right": show(p.right), "differences": [mask(n) for n in p.notes]} for p in pairs],
        "only_left": [show(p) for p in only_left], "only_right": [show(p) for p in only_right],
        "outside": [{"side": "left" if m == "-" else "right", "file": f, "line": n, "text": mask(t)} for m, f, n, t in outside[1]], "not_checked": report.skipped}))
