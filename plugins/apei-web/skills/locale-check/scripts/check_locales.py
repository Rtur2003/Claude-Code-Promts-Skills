#!/usr/bin/env python3
"""Compares translation files with their source language and with the plural rules of each language.

    check_locales.py [paths ...]              folders or files (default: the current folder)
    check_locales.py --source en-US           the language the others are translated from (default: en)
    check_locales.py --base main              only texts this branch added or changed, plus new hard-coded text in JSX

Reads JSON (i18next, next-intl, vue-i18n, FormatJS, Chrome extensions), ARB, Android strings.xml, iOS .strings
and .xcstrings, gettext PO, Java .properties, YAML (Rails), XLIFF (Angular), .NET .resx, and plain objects in
TypeScript, JavaScript, and PHP (Laravel). Standard library only, no network.
Exit codes: 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with --strict), 2 = something could not be checked.
"""

import argparse
import difflib
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import apei_report
import apei_yaml
import locale_code
import locale_files
import markup
import messages
import plurals

HINT = re.compile(r"(?:^|[^a-z])(?:_?locales?|locali[sz]ations?|i18n|langs?|languages?|translations?|messages|intl|l10n|nls)(?:[^a-z]|$)", re.I)
SKIP = re.compile(r"(?:^|/)(?:tests?|__tests__|fixtures?|spec|testdata|examples?)/")
CODE = re.compile(r"([A-Za-z]{2,3})(?:[-_](?:[A-Z][a-z]{3}|[a-z]{4}))?(?:[-_](?:r?[A-Z]{2}|[a-z]{2}|\d{3}))?(?:[-_@](?:valencia|tarask\w*|latin|cyrillic|informal|formal))?\Z")
READERS = {".json": "json", ".arb": "arb", ".xcstrings": "xcstrings", ".xml": "android", ".strings": "strings", ".properties": "properties",
           ".po": "po", ".yml": "yaml", ".yaml": "yaml", ".xlf": "xliff", ".xliff": "xliff", ".resx": "resx"}
SCRIPTS = {".ts": "ts", ".js": "js", ".mjs": "js", ".cjs": "js", ".php": "php"}
NO_READER = {".ftl": "Fluent", ".toml": "TOML", ".json5": "JSON5", ".stringsdict": ".stringsdict"}
SUSPECT = re.compile("[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u203a\u20ac\u2122]+")
UI_ATTRIBUTES = {"placeholder", "title", "alt", "aria-label", "label"}
FORMS = r"zero|one|two|few|many|other"


def is_locale(text):
    match = CODE.match(text)
    return bool(match) and (match.group(1).lower() in plurals.RULES or match.group(1).lower() in plurals.OTHER_LANGUAGES or match.group(1).lower() in plurals.OLD_CODES)


def locate(name):
    """(kind, group key, locale) for a file that may be a translation. The locale "" is a base file without a code."""
    path = Path(name)
    suffix, stem, parts = path.suffix.lower(), path.stem, list(path.parts[:-1])
    kind = READERS.get(suffix) or ("script" if suffix in SCRIPTS else "unread" if suffix in NO_READER else "")
    if not kind:
        return None
    if kind == "xcstrings":
        return kind, name, ""
    if kind == "android":
        folder = parts[-1] if parts else ""
        match = re.fullmatch(r"values(?:-(b\+[\w+]+|[a-z]{2,3}(?:-r[A-Z]{2})?))?", folder)
        if not match:
            return None
        code = (match.group(1) or "").removeprefix("b+").replace("+", "-").replace("-r", "-")
        return (kind, "/".join([*parts[:-1], "values*", path.name]), code) if not code or is_locale(code) else None
    if kind == "strings" or suffix == ".stringsdict":
        if not parts or not parts[-1].endswith(".lproj"):
            return None
        code = parts[-1][:-6]
        return kind, "/".join([*parts[:-1], "*.lproj", path.name]), "" if code == "Base" else code
    if kind == "po":
        for index in range(len(parts) - 1, -1, -1):
            if is_locale(parts[index]):
                return kind, "/".join([*parts[:index], "*", *parts[index + 1:], path.name]), parts[index]
        return kind, "/".join([*parts, "*.po"]), stem if is_locale(stem) else ""
    if re.fullmatch(r"[a-z]{2}[A-Z]{2}", stem) and is_locale(stem[:2]) and kind in ("json", "script"):  # enUS.ts, deDE.ts
        return kind, "/".join([*parts, "*" + suffix]), f"{stem[:2]}-{stem[2:]}"
    if is_locale(stem):
        return kind, "/".join([*parts, "*" + suffix]), stem
    for match in re.finditer(r"[._-]", stem):
        if is_locale(stem[match.end():]):
            return kind, "/".join([*parts, stem[:match.end()] + "*" + suffix]), stem[match.end():]
    if kind == "properties":
        return kind, "/".join([*parts, stem + "_*" + suffix]), ""
    if kind in ("xliff", "resx"):
        return kind, "/".join([*parts, stem + ".*" + suffix]), ""
    for index in range(len(parts) - 1, -1, -1):
        if is_locale(parts[index]):
            return kind, "/".join([*parts[:index], "*", *parts[index + 1:], path.name]), parts[index]
    return None


class File:
    def __init__(self, shown, name, locale, catalog, text):
        self.shown, self.name, self.locale, self.catalog, self.lines = shown, name, locale, catalog, text.splitlines()


class Checker:
    def __init__(self, report, args):
        self.report, self.args = report, args
        self.groups, self.unread = 0, {}
        self.cache, self.agreed = {}, {}

    # ---- reading

    def read(self, folder, shown, name, kind, locale):
        """[File]; more than one when a file holds several languages."""
        data = (folder / name).read_bytes()
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig" if data[:3] == b"\xef\xbb\xbf" else "utf-8"
        if kind == "strings" and data[:6] == b"bplist":
            self.report.skip(shown, "a compiled .strings file", incomplete=False)
            return []
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError as error:
            text = data.decode("latin-1")
            line = data.count(b"\n", 0, error.start) + 1
            if kind != "properties":  # Java reads these as Latin-1 when they are not UTF-8
                self.report.add("HIGH", "encoding", shown, line, "The file is not valid UTF-8, so letters outside ASCII show as question marks or boxes. Save it as UTF-8.")
        if encoding == "utf-8-sig" and kind in ("json", "arb", "properties"):
            self.report.add("LOW" if kind != "properties" else "MEDIUM", "encoding", shown, 1,
                            "The file starts with a byte order mark. JSON.parse in Node refuses it, and Java makes it part of the first key. Save it as UTF-8 without BOM.")
        try:
            if kind == "yaml":
                found = locale_files.read_yaml(text)
                return [File(shown, name, code or locale, catalog, text) for code, catalog in found.items()]
            if kind == "xcstrings":
                source, found = locale_files.read_xcstrings(text)
                files = [File(shown, name, code, catalog, text) for code, catalog in found.items()]
                for item in files:
                    item.is_source = item.locale == source
                return files
            catalog = {"json": locale_files.read_json, "arb": locale_files.read_arb, "android": locale_files.read_android,
                       "strings": locale_files.read_strings, "properties": locale_files.read_properties, "po": locale_files.read_po, "xliff": locale_files.read_xliff, "resx": locale_files.read_resx,
                       "script": lambda t: locale_code.read_script(t, SCRIPTS[Path(name).suffix.lower()])}[kind](text)
            if catalog is None:
                self.unread_scripts = getattr(self, "unread_scripts", 0) + 1
                return []
        except locale_files.Broken as error:
            self.report.add("HIGH", "syntax", shown, error.line, f"The file cannot be loaded: {error}. Every text in it is lost.")
            return []
        except apei_yaml.YamlError as error:
            twice = re.search(r"the key (.+) appears twice", str(error))
            if twice:
                self.report.add("MEDIUM", "duplicate-key", shown, error.line, f"The key {twice.group(1)} appears twice; YAML loaders keep only the last one or refuse the file. The rest of this file was not compared.")
            self.report.skip(shown, str(error))
            return []
        except (ValueError, AttributeError, TypeError) as error:
            self.report.skip(shown, f"not in the expected form ({type(error).__name__})")
            return []
        return [File(shown, name, locale or catalog.locale if kind in ("po", "xliff") else locale, catalog, text)]

    # ---- one group

    def group(self, key, files, kind, added):
        self.kind, self.added, self.cache, self.agreed = kind, added, {}, {}
        files = [f for f in files if f.catalog.entries or kind == "xliff"]
        if kind == "po":
            for item in files:
                if item.locale and plurals.language(item.locale) != plurals.language(self.args.source):
                    self.po(item)
            return
        if kind == "xliff":
            self.xliff(files)
            return
        source = self.source_of(files)
        if source is None:
            if len(files) > 1:
                self.report.skip(key, f"no file for the source language {self.args.source}; name it with --source", incomplete=False)
            return
        self.against(source, [f for f in files if f is not source], files)

    def xliff(self, files):
        """Each file holds the source next to the translation. The file without a language adds what is new."""
        base = next((f for f in files if not f.locale and not f.catalog.entries), None)
        for item in files:
            if item is base or not item.locale:
                continue
            both = locale_files.Catalog("xliff")
            both.entries = {**(base.catalog.source if base else {}), **item.catalog.source}
            source = File(base.shown if base else item.shown, base.name if base else item.name, self.args.source, both, "")
            self.against(source, [item], [source, item])

    def against(self, source, others, files):
        kind = self.kind
        if not others:
            return
        if kind == "json":
            suffixed = plural_bases(files)
            for item in files:
                fold(item.catalog, suffixed)
        self.i18next = kind == "json" and any(e.forms is not None for e in source.catalog.entries.values())
        self.icu = False
        texts = [text for entry in source.catalog.entries.values() for _, text in entry.texts() if text]
        self.families = self.families_of(kind, [t for t in texts if not messages.ICU_WORD.search(t)] or texts)
        self.icu = kind == "arb" or (kind in ("json", "xliff") and any(messages.ICU_WORD.search(t) for f in files for e in f.catalog.entries.values() for _, t in e.texts() if t))
        self.doubled = kind == "properties" and any("''" in t and "{0" in t for t in texts)
        self.groups += 1
        self.raw(source)
        self.own(source)
        locales = {f.locale.replace("_", "-") for f in files}
        for item in others:
            for key, base in source.catalog.entries.items():
                entry = item.catalog.entries.get(key)
                if entry is not None:
                    for name in self.surprises(base, entry):
                        self.agreed[key, name] = self.agreed.get((key, name), 0) + 1
                        self.agreed[item.shown, name] = self.agreed.get((item.shown, name), 0) + 1
        for item in others:
            self.raw(item)
            self.own(item)
            self.compare(source, item, locales)

    def source_of(self, files):
        marked = next((f for f in files if getattr(f, "is_source", False)), None)
        wanted = self.args.source.replace("_", "-").lower()
        exact = next((f for f in files if f.locale.replace("_", "-").lower() == wanted), None)
        base = next((f for f in files if not f.locale), None)
        if marked:
            return marked
        if exact and self.args.source_given:
            return exact
        same = [f for f in files if f.locale and plurals.language(f.locale) == plurals.language(wanted)]
        rank = {"en-us": 0, "en-gb": 1}
        return base or exact or (min(same, key=lambda f: (rank.get(f.locale.replace("_", "-").lower(), 2), -len(f.catalog.entries))) if same else None)

    @staticmethod
    def families_of(kind, texts):
        if kind == "arb":
            return {"brace"}
        if kind in ("android", "strings", "xcstrings"):
            return {"printf"}
        if kind in ("xliff", "resx", "php"):
            return {{"xliff": "brace", "resx": "number", "php": "colon"}[kind]}
        if kind == "yaml":
            return {"ruby"} | ({"double"} if any(messages.DOUBLE.search(t) for t in texts) else set())
        if kind == "properties":
            return {"brace" if any(re.search(r"\{[a-zA-Z_]\w*\}", t) for t in texts) else "number"}
        found = set()
        if any(messages.DOUBLE.search(t) for t in texts):
            found.add("double")
        if any(messages.RUBY.search(t) for t in texts):
            found.add("ruby")
        if sum(bool(messages.named(t, {"brace"})) for t in texts) >= max(1, len(texts) // 200):
            found.add("brace")
        if any(messages.printf(t, "sd@") for t in texts):
            found.add("printf")
        return found

    def surprises(self, base, entry):
        """Placeholders and select keys that the source text does not have."""
        before, after = [t for _, t in base.texts() if t], [t for _, t in entry.texts() if t]
        known = set().union(*(self.names(t, self.families) or () for t in before))
        found = {("name", n) for t in after for n in self.names(t, self.families) or () if n not in known}
        if "printf" in self.families:
            only = "sd@" if self.kind == "json" else ""
            most = max((len(messages.printf(t, only)) for t in before), default=0)
            found |= {("values", len(messages.printf(t, only))) for t in after if len(messages.printf(t, only)) > most}
        if self.icu:
            ours, theirs = self.choices(before), self.choices(after)
            found |= {("select", name, word) for name in ours.keys() & theirs.keys() for word in theirs[name] - ours[name]}
        return found

    @staticmethod
    def choices(texts):
        found = {}
        for text in texts:
            if messages.ICU_WORD.search(text):
                try:
                    for name, word, selectors in messages.icu(text)[1]:
                        if word == "select":
                            found.setdefault(name, set()).update(selectors)
                except messages.IcuError:
                    pass
        return found

    def level(self, item, key, surprise):
        """HIGH, or MEDIUM when three languages or five texts of the file say the same: then the source was changed,
        or the program passes more than the source shows."""
        return "MEDIUM" if self.agreed.get((key, surprise), 0) >= 3 or self.agreed.get((item.shown, surprise), 0) >= 5 else "HIGH"

    STALE = " Other translations have it too: either the source was changed later, or the program passes this value as well. Look at the call."

    # ---- findings

    def add(self, severity, rule, item, line, message, evidence="", also=()):
        """`also` are (file, line) places whose change makes the finding new, such as the source text."""
        if self.added is not None and not any(number in self.added.get(f.name, {}) for f, number in ((item, line), *also)):
            return
        self.report.add(severity, rule, item.shown, line, message, evidence, item.lines)

    def new(self, *places):
        return self.added is None or any(line in self.added.get(item.name, {}) for item, line in places)

    def raw(self, item):
        """Damage that shows in the bytes."""
        self.report.checked += 1
        runs = []
        for number, line in enumerate(item.lines, 1):
            for match in SUSPECT.finditer(line):
                piece = match.group()
                try:
                    decoded = b"".join(c.encode("latin-1") if ord(c) < 256 else c.encode("cp1252") for c in piece).decode("utf-8")
                except UnicodeError:
                    continue
                if not re.fullmatch(r"[\u0080-\u00a0]+", decoded):
                    runs.append((number, piece, decoded))
        strong = [r for r in runs if re.match("[\u00c2\u00c3][^\\s\u00ab\u00bb\u2018-\u201d]|\u00e2\u20ac|[\u00c4\u00c5][\u00a1-\u00a9\u00ac-\u00ba\u00bc-\u00bf]", r[1])]
        if not strong and len({r[1] for r in runs}) < 4:
            runs = []  # such as a capital letter in front of a quotation mark
        if runs:
            number, piece, decoded = (strong or runs)[0]
            self.add("HIGH", "mojibake", item, number,
                     f"UTF-8 text was read with the wrong encoding and saved again: \"{piece}\" should be \"{decoded}\" ({count(len(runs), 'place')} in this file). Restore the file from before that step.",
                     item.lines[number - 1].strip())
        lost = next((n for n, line in enumerate(item.lines, 1) if "\ufffd" in line), 0)
        if lost:
            self.add("HIGH", "mojibake", item, lost, "The replacement character U+FFFD stands where a letter was lost. Restore the text from its original.", item.lines[lost - 1].strip())

    def own(self, item):
        """Checks that need only this file."""
        for key, line, first, same in item.catalog.duplicates:
            if self.kind == "android":
                self.add("HIGH", "duplicate-key", item, line, f"{short(key)} is already defined on line {first}; the Android build stops on duplicate resources.")
            else:
                self.add("LOW" if same else "MEDIUM", "duplicate-key", item, line, f"{short(key)} is already defined on line {first}" + ("." if same else " with another text; only one of the two is used, usually the last."))
        needed = plurals.forms(item.locale) if item.locale else None
        lacking, numberless = {}, []
        for key, entry in item.catalog.entries.items():
            choices = [(entry.forms, "")] if entry.forms is not None else []
            if entry.text and self.icu and (self.kind == "arb" or messages.ICU_WORD.search(entry.text)):
                try:
                    _, found = messages.icu(entry.text)
                    choices += [(selectors, name) for name, word, selectors in found if word == "plural"]
                except messages.IcuError as error:
                    self.add("HIGH", "icu-syntax", item, entry.line, f"{short(key)}: {error}. ICU formatters throw on this text instead of showing it.", entry.text)
                    continue
            if self.kind == "android" and entry.text is not None:
                for _, text in entry.texts():
                    bare = re.sub(r"<[^<>]*>", "", text).strip()
                    if re.search(r"(?<!\\)(?:\\\\)*'", bare) and '"' not in bare:
                        self.add("HIGH", "apostrophe", item, entry.line, f"{short(key)}: an apostrophe in strings.xml must be written \\' (or the whole text put in double quotes), otherwise the resource compiler rejects or cuts the text.", text)
                        break
            for selectors, variable in choices:
                if not any(selectors.values()) or needed is None:
                    continue
                exact = {"one"} if "=1" in selectors else set()
                gone = tuple(f for f in needed[0] if f not in selectors and f not in exact and not (f == "zero" and "=0" in selectors))
                if "other" in gone and self.kind == "json" and self.i18next and len(gone) == len(needed[0]):
                    continue
                if gone:
                    lacking.setdefault(gone, []).append((key, entry.line))
                one = selectors.get("one")
                if one and needed[2] in ("wide", "zero") and not re.search(r"#|\{|%|\d|\$", one) and re.search(r"#|\{|%", selectors.get("other") or selectors.get("many") or ""):
                    numberless.append((key, entry.line, one))
        for gone, keys in lacking.items():
            keys = [k for k in keys if self.new((item, k[1]))]
            if keys:
                self.report.add("MEDIUM", "plural-forms", item.shown, keys[0][1],
                                f"{count(len(keys), 'plural text')} in {item.locale} {'has' if len(keys) == 1 else 'have'} no form for {', '.join(gone)}: {names(k[0] for k in keys)}. "
                                f"The language needs {', '.join(needed[0])} for whole numbers (CLDR 49); numbers without their own form get the wrong ending, or another language.", allow_in=item.lines)
        numberless = [n for n in numberless if self.new((item, n[1]))]
        if numberless:
            other = "0 as well" if needed[2] == "zero" else "21, 31, 101 and others too" if plurals.language(item.locale) not in ("fil", "ceb", "tl") else "most numbers"
            self.report.add("LOW" if needed[2] == "zero" else "MEDIUM", "plural-number", item.shown, numberless[0][1],
                            f"{count(len(numberless), 'text')} for the form `one` {'does' if len(numberless) == 1 else 'do'} not show the number: {names(n[0] for n in numberless)}. In {item.locale}, `one` covers {other}, so a fixed \"one\" is wrong there.",
                            numberless[0][2], item.lines)

    def compare(self, source, item, locales):
        ours, theirs = source.catalog.entries, item.catalog.entries
        parts = item.locale.replace("_", "-").split("-")
        partial = plurals.language(item.locale) == plurals.language(source.locale or self.args.source) or any("-".join(parts[:n]) in locales for n in range(1, len(parts)))
        missing = [k for k in ours if k not in theirs and self.new((source, ours[k].line))]
        spelled = lambda key: self.kind == "arb" and any(key.endswith(end) and key[:-len(end)] + "Other" in ours for end in ("Zero", "One", "Two", "Few", "Many"))
        missing = [k for k in missing if not spelled(k)] if not item.catalog.open else []
        if self.kind == "android":  # a translated array replaces the whole array, there is no fallback for one entry
            short_lists = [k for k in missing if k.endswith("]") and k[:k.rindex("[")] + "[0]" in theirs]
            missing = [k for k in missing if k not in short_lists]
            for name in sorted({k[:k.rindex("[")] for k in short_lists}):
                self.add("MEDIUM", "array-length", item, theirs[name + "[0]"].line, f"The array `{name}` has {sum(k.startswith(name + '[') for k in theirs)} entries here and {sum(k.startswith(name + '[') for k in ours)} in the source. "
                         "Code that reads it by position shows the wrong text or crashes.", also=((source, ours[name + "[0]"].line),))
        extra = [k for k in theirs if k not in ours and not spelled(k) and k not in source.catalog.done_by_format and self.new((item, theirs[k].line))]
        if missing and not partial:
            share = len(missing) / len(ours)
            self.report.add("MEDIUM" if share <= 0.25 or self.added is not None else "LOW", "missing-keys", item.shown, 0,
                            f"{len(missing)} of {len(ours)} texts from {source.shown} {'is' if len(missing) == 1 else 'are'} missing ({percent(share)}): {names(missing)}. People see the fallback language, or the bare key where no fallback is set.")
        if extra and not source.catalog.open:
            self.report.add("LOW", "extra-keys", item.shown, theirs[extra[0]].line,
                            f"{count(len(extra), 'key')} {'does' if len(extra) == 1 else 'do'} not exist in {source.shown}: {names(extra)}. Usually left over after a rename; check that the renamed text was translated.", allow_in=item.lines)
        empty, copies, long_ones = [], [], 0
        for key, entry in theirs.items():
            base = ours.get(key)
            if base is None or entry.text is None or base.text is None:
                continue
            before, after = [t for _, t in base.texts()], [t for _, t in entry.texts()]
            if any(re.search(r"[^\W\d_]{2}", b) for b in before) and not any(a.strip() for a in after):
                if self.new((item, entry.line)):
                    empty.append((key, entry.line))
                continue
            places = ((source, base.line),)
            self.placeholders(source, item, key, base, entry, places)
            self.markup(item, key, before, after, entry, places)
            self.nested(item, key, before, after, entry, ours, places)
            plain = " ".join(locale_files.visible(before[0]).split())
            words = re.findall(r"[^\W\d_]{2,}", re.sub(r"\{\{?[^{}]*\}?\}|%\S+|https?://\S+", " ", plain))
            if len(words) > 2 and len(plain) > 14 and not all(re.fullmatch(r"(.)\1*", w) for w in words):  # not a date pattern
                long_ones += 1
                if before == after and "same" not in entry.flags and self.new((item, entry.line)):
                    copies.append((key, entry.line))
        if empty and not partial:
            self.report.add("MEDIUM" if len(empty) <= len(ours) / 4 else "LOW", "empty", item.shown, empty[0][1],
                            f"{count(len(empty), 'text')} {'is' if len(empty) == 1 else 'are'} empty although the source has one: {names(k for k, _ in empty)}. Many libraries show nothing then, not the fallback. Translate them or remove the keys.", allow_in=item.lines)
        if copies and not partial and (len(copies) > 2 or self.added is not None or len(copies) / long_ones > 0.05):
            self.report.add("LOW", "untranslated", item.shown, copies[0][1],
                            f"{len(copies)} of {long_ones} longer texts ({percent(len(copies) / long_ones)}) are the same as in {source.shown}: {names(k for k, _ in copies)}.", allow_in=item.lines)

    def placeholders(self, source, item, key, base, entry, places, families=None):
        families = self.families if families is None else families
        if families & {"double", "ruby", "python", "brace", "number", "colon"}:
            before = [self.names(t, families) for _, t in base.texts()]
            if None in before:
                return
            known, always = set().union(*before), set.intersection(*before) if before else set()
            always -= self.grammar_only(base)
            if self.kind == "yaml" and re.search(r"(?:^|\.)errors\.", str(key)):
                known = known | {"attribute", "model", "value", "count"}  # Rails always passes these
            reported = False
            for form, text in entry.texts():
                here = self.names(text, families) if text.strip() else None
                if here is None and self.icu and known and text.strip() and not reported and self.kind != "arb" and not messages.ICU_WORD.search(text):
                    reported = True  # texts with a plural or select, and ARB files, are read in own()
                    self.add("HIGH", "icu-syntax", item, entry.line, f"{short(key)}: the source is a valid ICU message and this text is not, because of its braces. ICU formatters throw on it instead of showing it.", text, places)
                if here is None or reported:
                    continue
                unknown = here - known
                if unknown:
                    reported = True
                    name = sorted(unknown)[0]
                    near = difflib.get_close_matches(name, known - here, 1, 0.5) or sorted(known - here)[:1]
                    level = self.level(item, key, ("name", name))
                    self.add(level, "placeholder", item, entry.line,
                             f"{short(key)}: the placeholder {self.shown(name, families)} does not exist in the source text, so the program leaves it unfilled or fails."
                             + (f" The source has {self.shown(near[0], families)}; a placeholder name must not be translated." if near and level == "HIGH" else "")
                             + (self.STALE if level == "MEDIUM" else ""), text, places)
                    continue
                gone = always - here
                if gone and form not in ("zero", "one", "two") and (form or entry.forms is None):
                    reported = True
                    note = self.quoted(text, gone)
                    self.add("HIGH" if note else "MEDIUM", "placeholder", item, entry.line,
                             f"{short(key)}: {', '.join(self.shown(n, families) for n in sorted(gone))} from the source text is missing in the translation" + (note or ", so the value never appears."), text, places)
        if "printf" in families and not ("python" in families and any(messages.PYTHON.search(t) for _, t in base.texts())):
            self.printf(item, key, base, entry, places)

    def nested(self, item, key, before, after, entry, ours, places):
        """i18next: `$t(other.key)` puts another text in. A translated key finds nothing."""
        if self.kind != "json" or "$t(" not in "".join(a or "" for a in after):
            return
        known = {name for text in before for name in messages.NESTED.findall(text or "")}
        wrong = sorted({name for text in after for name in messages.NESTED.findall(text or "")} - known)
        if known and wrong and ":" not in wrong[0] and wrong[0] not in ours:
            self.add("HIGH", "placeholder", item, entry.line,
                     f"{short(key)}: $t({wrong[0]}) names a text that does not exist, so the key itself is shown. The source has $t({sorted(known)[0]}); a key must not be translated.", after[0], places)

    def quoted(self, text, gone):
        """A placeholder that is there but switched off by an apostrophe in front of it."""
        name = sorted(gone)[0]
        if "'" not in text or self.kind == "xliff" or not self.icu and not self.doubled or not re.search(r"\{\s*%s\b" % re.escape(name), text):
            return ""
        return f": it stands in the text, but the apostrophe before it starts quoted text in {'ICU messages' if self.icu else 'java.text.MessageFormat'}. Write two apostrophes ('') or a typographic one (\u2019)."

    def names(self, text, families):
        """Names of the placeholders in a text, or None when it is an ICU message that cannot be read."""
        text = text or ""
        memory = (text, tuple(sorted(families)))
        if memory not in self.cache:
            self.cache[memory] = self.read_names(text, families)
        return self.cache[memory]

    def read_names(self, text, families):
        if self.icu and (self.kind != "xliff" or messages.ICU_WORD.search(text)) and "brace" in families | ({"brace"} if messages.ICU_WORD.search(text) else set()):
            try:
                return set(messages.icu(text)[0])
            except messages.IcuError:
                return None
        if self.doubled and "{" in text:  # java.text.MessageFormat: a single apostrophe quotes up to the next one
            text = re.sub(r"'[^']*(?:'|\Z)", " ", text.replace("''", "\u2019"))
        return messages.named(text, families)

    def grammar_only(self, base):
        """ICU arguments that only choose a form and never print a value; a language may do without them."""
        found = set()
        for _, text in base.texts():
            if self.icu and messages.ICU_WORD.search(text or ""):
                try:
                    arguments, choices = messages.icu(text)
                except messages.IcuError:
                    return found
                shows = {name for name, word, selectors in choices if word != "select" and any("#" in t for t in selectors.values())}
                found |= {name for name, kind in arguments.items() if kind in ("select", "plural", "selectordinal") and name not in shows}
        return found

    @staticmethod
    def shown(name, families):
        return ":%s" % name if "colon" in families else "{{%s}}" % name if "double" in families else "%%{%s}" % name if "ruby" in families else "%%(%s)" % name if "python" in families and "brace" not in families else "{%s}" % name

    def printf(self, item, key, base, entry, places):
        only = "sd@" if self.kind == "json" else ""
        known = {}
        for _, text in base.texts():
            known.update(messages.printf(text or "", only))
        for form, text in entry.texts():
            here = messages.printf(text or "", only)
            if not text or (not known and not here):
                continue
            extra = sorted(set(here) - set(known))
            wrong = sorted(p for p in set(here) & set(known) if here[p] != known[p] and not (self.kind in ("android", "json") and here[p] in ("text",)))
            if extra and (known or self.kind != "json"):
                if not known and not re.search(r"%\d+\$|%@", text):
                    continue  # a plain percent sign in a text that is never formatted
                level = self.level(item, key, ("values", len(here)))
                self.add(level, "placeholder", item, entry.line,
                         f"{short(key)}: the translation asks for {count(len(here), 'value')}, the source passes {len(known)}. The extra one crashes the formatter or prints garbage." + (self.STALE if level == "MEDIUM" else ""), text, places)
                return
            if wrong:
                self.add("HIGH", "placeholder", item, entry.line,
                         f"{short(key)}: value {wrong[0]} is {known[wrong[0]]} in the source but {here[wrong[0]]} in the translation. Keep the type, and number the placeholders (%1$s, %2$d) when their order changes.", text, places)
                return
            if len(here) < len(known) and form not in ("zero", "one", "two") and (form or entry.forms is None):
                self.add("MEDIUM", "placeholder", item, entry.line,
                         f"{short(key)}: the source shows {count(len(known), 'value')}, the translation only {len(here)}.", text, places)
                return

    def markup(self, item, key, before, after, entry, places):
        """Tags and ICU select keys."""
        if self.icu:
            ours, theirs = self.choices([t for t in before if t]), self.choices([t for t in after if t])
            for name in ours.keys() & theirs.keys():
                new = sorted(theirs[name] - ours[name])
                if new:
                    level = min((self.level(item, key, ("select", name, word)) for word in new), key=("HIGH", "MEDIUM").index)
                    self.add(level, "select-key", item, entry.line,
                             f"{short(key)}: the choices {', '.join(new)} of {{{name}, select}} do not exist in the source. The program passes the source words, so these texts are never shown; "
                             + ("the source text was probably changed later." if level == "MEDIUM" else "do not translate the keys."), after[0], places)
            before, after = ([re.sub(r"'<[^']*'", " ", t or "") for t in texts] for texts in (before, after))
        if "<" not in "".join(t or "" for t in before + after):
            return
        source = [messages.tags(t or "") for t in before]
        if not all(balanced for balanced, _ in source):
            return
        known = set().union(*(set(names) for _, names in source))
        for text in after:
            balanced, found = messages.tags(text or "")
            if not balanced and (found or known):
                self.add("MEDIUM", "tags", item, entry.line, f"{short(key)}: a tag is opened and not closed, or closed and not opened. The rest of the page can take on its style, or the renderer refuses the text.", text, places)
                return
            gone = {t for t in known - set(found) if t.lower() not in messages.STYLE_TAGS | {"head", "body", "html", "script", "style", "title", "meta", "iframe"}}
            if gone and len(after) == 1:
                self.add("MEDIUM", "tags", item, entry.line, f"{short(key)}: <{sorted(gone)[0]}> from the source is missing, so a link or component disappears in this language.", text, places)
                return

    def po(self, item):
        self.groups += 1
        self.icu = self.doubled = self.i18next = False
        self.raw(item)
        catalog = item.catalog
        for key, line, first, _ in catalog.duplicates:
            self.add("HIGH", "duplicate-key", item, line, f"{short(key)} is already defined on line {first}; msgfmt stops with an error on duplicates.")
        empty, copies, plural_wrong = [], [], []
        for key, entry in catalog.entries.items():
            source = catalog.source[key]
            if "fuzzy" in entry.flags or not any(t.strip() for _, t in entry.texts()):
                if self.new((item, entry.line)):
                    empty.append((key, entry.line))
                continue
            if entry.forms is not None and catalog.plurals and len(entry.forms) != catalog.plurals and self.new((item, entry.line)):
                plural_wrong.append((key, entry.line, len(entry.forms)))
            families = {"python", "printf"} if "python-format" in entry.flags else {"brace"} if any(f.endswith("brace-format") for f in entry.flags) \
                else {"printf"} if any(re.match(r"(?!no-)[\w-]+-format$", f) for f in entry.flags) else {"python", "ruby"}
            if "no-python-format" in entry.flags:
                families = set()
            translated = entry
            if entry.forms and len(entry.forms) > 1:  # only the last form stands for "many"; the others may spell the number out
                last = max(entry.forms, key=int)
                translated = locale_files.Entry("", entry.line, {("other" if n == last else "two" if int(n) else "one"): t for n, t in sorted(entry.forms.items(), key=lambda f: int(f[0]))}, entry.flags)
            self.placeholders(item, item, short(key), source, translated, (), families)
            self.markup(item, key, [t for _, t in source.texts()], [t for _, t in entry.texts()], entry, ())
        if plural_wrong:
            fewer = any(p[2] < catalog.plurals for p in plural_wrong)
            self.report.add("HIGH" if fewer else "MEDIUM", "plural-forms", item.shown, plural_wrong[0][1],
                            f"{count(len(plural_wrong), 'entry', 'entries')} with {plural_wrong[0][2]} plural texts, but the header says nplurals={catalog.plurals}: {names(short(p[0]) for p in plural_wrong)}. " + ("Some numbers have no text." if fewer else "The extra text is never shown, and `msgfmt --check` reports an error."), allow_in=item.lines)
        if empty:
            total = len(catalog.entries)
            self.report.add("LOW", "missing-keys", item.shown, empty[0][1], f"{len(empty)} of {total} texts ({percent(len(empty) / total)}) are empty or marked fuzzy, so the source text is shown.", allow_in=item.lines)


def plural_bases(files):
    """Keys that i18next splits by plural form: item_one, item_other. Two forms must exist in one file."""
    found = set()
    for item in files:
        forms = {}
        for key in item.catalog.entries:
            match = re.fullmatch(rf"(.+?)_({FORMS})", key)
            if match:
                forms.setdefault(match.group(1), set()).add(match.group(2))
        found |= {base for base, seen in forms.items() if len(seen) > 1 and "other" in seen}
    return {base for base in found if not base.endswith("_ordinal")}


def fold(catalog, bases):
    """Joins item_one, item_few, item_other into one entry `item` with forms; ordinals are left out."""
    entries = {}
    for key, entry in catalog.entries.items():
        match = re.fullmatch(rf"(.+?)(_ordinal)?_({FORMS})", key)
        if match and match.group(2):
            continue
        if match and match.group(1) in bases:
            whole = entries.setdefault(match.group(1), locale_files.Entry("", entry.line, {}))
            if whole.forms is not None:
                whole.forms[match.group(3)] = entry.text
        elif key in bases and key in entries:
            continue
        else:
            entries[key] = entry
    catalog.entries = entries


def short(key):
    key = str(key).split("\x04")[-1]
    return "`" + (key if len(key) <= 60 else key[:57] + "...").replace("\n", " ") + "`"


def names(keys):
    keys = [str(k) for k in keys]
    text = ", ".join(k if k.startswith("`") else short(k) for k in keys[:4])
    return text + (f" and {len(keys) - 4} more" if len(keys) > 4 else "")


def count(number, word, plural=""):
    return f"{number} {word if number == 1 else plural or word + 's'}"


def percent(share):
    return "under 1%" if 0 < share < 0.01 else f"{share:.0%}"


def without_new_commas(folder, base, added):
    """A new last entry in a JSON file gives the line above it a comma. That line is not a new text."""
    start = apei_report.merge_base(folder, base)
    for name in [n for n in added if n.endswith((".json", ".arb"))]:
        old = {line.rstrip().rstrip(",") for line in (apei_report.show(folder, start, name) or "").splitlines()}
        added[name] = {number: line for number, line in added[name].items() if line.rstrip().rstrip(",") not in old}


def hard_coded(folder, added, report, shown_name):
    """New visible text in components of a project that keeps its texts in translation files."""
    for name, lines in added.items():
        kind = {".tsx": "jsx", ".jsx": "jsx", ".vue": "vue", ".svelte": "svelte"}.get(Path(name).suffix.lower())
        if not kind or re.search(r"(?:^|/)(?:__tests__|tests?|e2e)/|\.(?:test|spec|stories)\.", name):
            continue
        text = apei_report.read_text(folder / name, 3_000_000)
        if text is None:
            continue
        try:
            tree = markup.read(text, kind)
        except (markup.MarkupError, RecursionError) as error:
            report.skip(shown_name(name), f"could not be read: {error}")
            continue
        report.checked += 1
        found = []
        for node in markup.walk(tree.nodes):
            if node.tag in ("code", "pre", "style", "script", "kbd", "Trans", "FormattedMessage", "title") and node.tag != "title":
                continue
            found += [(c.line, c.text) for c in node.children if isinstance(c, markup.Text)]
            found += [(a.line, a.value) for a in node.attrs.values() if a.name in UI_ATTRIBUTES and a.value]
        source = text.splitlines()
        for line, value in found:
            value = " ".join(value.split())
            if line in lines and len(re.findall(r"[^\W\d_]{2,}", value)) and re.search(r"[^\W\d_]{3,}", value) and not re.fullmatch(r"[A-Z0-9_./:@#-]+|https?://\S+|\S+@\S+", value):
                report.add("LOW", "hard-coded", shown_name(name), line, "This new text is written into the component, so it stays in one language. Move it to the translation files.", value, source)


def main():
    parser = argparse.ArgumentParser(description="Compares translation files with their source language and with the plural rules of each language.")
    parser.add_argument("paths", nargs="*", default=["."], help="folders or files (default: the current folder)")
    parser.add_argument("--source", metavar="LOCALE", help="the language the others are translated from (default: en)")
    parser.add_argument("--base", metavar="REF", help="only report texts added or changed since the merge base with REF")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    args.source_given, args.source = bool(args.source), args.source or "en"
    report = apei_report.Report("locale-check")
    checker = Checker(report, args)
    for given in args.paths:
        root, only = Path(given), None
        if not root.exists():
            report.skip(given, "does not exist")
            continue
        if root.is_file():  # one translation: compare it with its source next to it
            only, up = root.resolve(), root.resolve().parent
            place = locate("/".join(only.parts[-4:]))
            root = up.parent if place and "*" in place[1].split("/")[-2:-1][0:1] or up.name.endswith(".lproj") or up.name.startswith("values") else up
            given = root.as_posix()
        added = apei_report.added_lines(root, args.base) if args.base else None
        if args.base and added is None:
            report.skip(given, f"git cannot compare with {args.base}")
            continue
        if added:
            without_new_commas(root, args.base, added)

        def shown_name(name, given=given, root=root):
            return name if given == "." else (root / name).as_posix()
        inside = "/".join(root.resolve().parts[-3:])
        groups = {}
        for name in apei_report.walk(root, args.exclude):
            place = locate(name)
            if place and not SKIP.search(name):
                kind, key, locale = place
                if kind in ("json", "yaml", "script", "unread") and not HINT.search(name) and not HINT.search(inside):
                    key = "?" + key
                groups.setdefault((kind, key), []).append((name, locale))
        for (kind, key), members in sorted(groups.items()):
            locales = {locale for _, locale in members}
            wanted = plurals.language(args.source)
            if kind not in ("xcstrings", "po", "xliff"):
                has_source = any(not c or plurals.language(c) == wanted for c in locales)
                if len(locales) < 2 or (key.startswith("?") and (len(locales) < 3 or not has_source)):
                    continue
            if kind == "unread":
                if has_source and not key.startswith("?"):
                    checker.unread[shown_name(key)] = f"{len(members)} {NO_READER[Path(members[0][0]).suffix.lower()]} files; there is no reader for this format"
                continue
            if kind == "script" and key.startswith("?"):
                continue
            if added is not None and not any(name in added for name, _ in members):
                continue
            if only is not None and not any((root / name).resolve() == only for name, _ in members):
                continue
            files = []
            for name, locale in members:
                files += checker.read(root, shown_name(name), name, kind, locale)
            if kind == "script":
                kind = "php" if members[0][0].endswith(".php") else "json"
                if len(files) < len(members):
                    if len(files) > 1 or has_source and any(re.search(r"[\"'`]", apei_report.read_text(root / name, 2_000_000) or "") for name, _ in members):
                        checker.unread[shown_name(key)] = f"{len(members) - len(files)} of {len(members)} translation files are code that is no plain list of texts; export them to JSON to compare them"
                if len(files) < 2:
                    continue
            checker.group(shown_name(key.lstrip("?")), files, kind, added)
        if added is not None:
            hard_coded(root, added, report, shown_name)
        if only is not None:
            report.findings = [f for f in report.findings if Path(f["path"]).resolve() == only]
    for key, why in sorted(checker.unread.items()):
        report.skip(key, why, incomplete=not report.checked)
    if not args.base and not report.checked and not report.incomplete:
        report.note("No translation files with a source language were found.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
