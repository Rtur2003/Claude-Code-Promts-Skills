"""Tests for locale-check (plugins/apei-web). No network, standard library only."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_a11y_check import load
from test_scripts import TempCase, call_main, write

tool = load("locale-check", "check_locales.py")


class LocaleCase(TempCase):
    def run_on(self, files, *args, folder="app"):
        write(self.root / folder, {n: t if isinstance(t, str) else json.dumps(t, ensure_ascii=False, indent=2) for n, t in files.items()})
        code, output = call_main(tool, self.root / folder, "--format", "json", *args)
        report = json.loads(output)
        return code, sorted(((f["severity"], f["rule"]) for f in report["findings"]), key=lambda f: (("HIGH", "MEDIUM", "LOW").index(f[0]), f[1])), report

    def pair(self, en, other, locale="de", *args):
        """Findings for two JSON files; the folder is emptied by using a new name each time."""
        self.number = getattr(self, "number", 0) + 1
        return self.run_on({"locales/en.json": en, f"locales/{locale}.json": other}, *args, folder=f"case {self.number}")


class Plurals(unittest.TestCase):
    def test_table_matches_cldr(self):
        """Read by hand from plurals.json of CLDR 49."""
        expected = {"tr": "one other", "ar": "zero one two few many other", "pl": "one few many", "ru": "one few many", "ja": "other", "cs": "one few other", "he": "one two other",
                    "fr": "one other", "lv": "zero one other", "cy": "zero one two few many other", "zh": "other", "lt": "one few other", "ro": "one few other"}
        for code, forms in expected.items():
            self.assertEqual(" ".join(tool.plurals.forms(code)[0]), forms, code)
        self.assertEqual(tool.plurals.forms("ru")[2], "wide")
        self.assertEqual(tool.plurals.forms("tr")[2], "-")
        self.assertEqual(tool.plurals.forms("fr")[2], "zero")
        self.assertEqual(tool.plurals.forms("es")[1], ("many",))
        self.assertEqual(tool.plurals.forms("iw"), tool.plurals.forms("he"))
        self.assertEqual(tool.plurals.forms("vi"), (("other",), ("one",), "zero"))
        self.assertIsNone(tool.plurals.forms("xx"))


class Json(LocaleCase):
    def test_clean_pair_is_quiet(self):
        en = {"nav": {"home": "Home page", "hello": "Hello {{name}}"}, "size": "100% of {{total}}", "ok": "OK", "list": ["a", "b"]}
        de = {"nav": {"home": "Startseite", "hello": "Hallo {{ name }}"}, "size": "100 % von {{total}}", "ok": "OK", "list": ["c"]}
        code, findings, report = self.pair(en, de)
        self.assertEqual((code, findings, report["checked"]), (0, [], 2))

    def test_missing_extra_empty_copied(self):
        en = {f"k{i}": f"Text number {i} of the list" for i in range(8)}
        de = {**{f"k{i}": f"Eintrag Nummer {i} in dieser Liste" for i in range(6)}, "k6": "", "old": "Alt"}
        code, findings, report = self.pair(en, de)
        self.assertEqual((code, findings), (0, [("MEDIUM", "empty"), ("MEDIUM", "missing-keys"), ("LOW", "extra-keys")]))
        self.assertIn("1 of 8 texts", next(f["message"] for f in report["findings"] if f["rule"] == "missing-keys"))
        self.assertEqual(self.pair(en, en)[1], [("LOW", "untranslated")])
        self.assertEqual(self.pair(en, en, "en-GB")[1], [])
        self.assertEqual(self.pair({"a": "Text"}, {}, "en-GB")[0], 2)  # nothing to compare is not a pass

    def test_regional_file_may_be_partial(self):
        files = {"i18n/en.json": {"a": "One text", "b": "Two texts"}, "i18n/pt.json": {"a": "Um texto", "b": "Dois textos"}, "i18n/pt-BR.json": {"a": "Um texto só"}}
        self.assertEqual(self.run_on(files)[1], [])

    def test_placeholders(self):
        for en, other, severity in (("Hi {{name}}", "Hallo {{Name}}", "HIGH"), ("Hi {{name}}", "Hallo", "MEDIUM"), ("Hi {name}", "Merhaba {ad}", "HIGH"), ("Hi {name}", "Merhaba {name}", ""),
                                    ("%s of %d", "%d von %s", "HIGH"), ("%{count} left", "noch %{anzahl}", "HIGH"), ("{{a}} by {{b}}", "{{b}}: {{a}}", "")):
            findings = self.pair({"x": en}, {"x": other})[1]
            if en.startswith("%s"):  # JSON files keep the order of unnumbered values only by type
                self.assertTrue(findings, en)
            else:
                self.assertEqual(findings, [(severity, "placeholder")] if severity else [], en + " / " + other)
        report = self.pair({"x": "Hi {name}"}, {"x": "Merhaba {ad}"}, "tr")[2]
        self.assertIn("The source has {name}", report["findings"][0]["message"])

    def test_placeholder_that_several_languages_share_is_medium(self):
        files = {"locales/en.json": {"x": "Block domain", "y": "Hi {0}"}, **{f"locales/{c}.json": {"x": "X {0}", "y": "Y {0}"} for c in ("de", "fr", "es")}}
        self.assertEqual({f[0] for f in self.run_on(files)[1]}, {"MEDIUM"})

    def test_icu(self):
        en = "{count, plural, one {# file} other {# files}}"
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# dosya} other {# dosya}}"}, "tr")[1], [])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# dosya} diğer {# dosya}}"}, "tr")[1], [("HIGH", "icu-syntax")])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# plik} other {# plików}}"}, "pl")[1], [("MEDIUM", "plural-forms")])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# plik} few {# pliki} many {# plików} other {# pliku}}"}, "pl")[1], [])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, other {# ファイル}}"}, "ja")[1], [])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# file} other {# Dateien}"})[1], [("HIGH", "icu-syntax")])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {один файл} few {# файла} many {# файлов} other {# файла}}"}, "ru")[1], [("MEDIUM", "plural-number")])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {bir dosya} other {# dosya}}"}, "tr")[1], [])
        # An open brace in a text without a plural: the formatter throws there too, when the catalog is ICU.
        self.assertEqual(self.pair({"x": en, "y": "Hello {name}", "z": "Pay {n, number}"}, {"x": "{count, plural, one {# Datei} other {# Dateien}}", "y": "Hallo {name", "z": "Zahle {n, number"})[1], [("HIGH", "icu-syntax"), ("HIGH", "icu-syntax")])
        self.assertEqual(self.pair({"x": en, "y": "Type {{x}} or }", "z": "Hi"}, {"x": "{count, plural, one {# Datei} other {# Dateien}}", "y": "Schreib {{x}} oder {", "z": "Hallo :-}"})[1], [])
        # Vietnamese `one` is optional (new in CLDR 49), but it covers 0 and 1.
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {Một tệp} other {# tệp}}"}, "vi")[1], [("LOW", "plural-number")])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, one {# tệp} other {# tệp}}"}, "vi")[1], [])
        self.assertEqual(self.pair({"x": en}, {"x": "{count, plural, other {# tệp}}"}, "vi")[1], [])
        select = "{who, select, male {He} female {She} other {They}} liked {item}"
        self.assertEqual(self.pair({"x": select}, {"x": "{who, select, erkek {O} other {O}} beğendi: {item}"}, "tr")[1], [("HIGH", "select-key")])
        code, findings, report = self.pair({"x": en, "y": "Delete the {item}"}, {"x": "{count, plural, one {# fichier} other {# fichiers}}", "y": "Suppression de l'{item}"}, "fr")
        self.assertEqual(findings, [("HIGH", "placeholder")])
        self.assertIn("apostrophe", report["findings"][0]["message"])
        self.assertEqual(self.pair({"x": en, "y": "Don't delete {item}"}, {"x": "{count, plural, one {# fichier} other {# fichiers}}", "y": "N'effacez pas {item}"}, "fr")[1], [])

    def test_i18next_suffixes(self):
        en = {"item_one": "{{count}} item", "item_other": "{{count}} items", "card_other": "Another card"}
        self.assertEqual(self.pair(en, {"item_one": "{{count}} элемент", "item_few": "{{count}} элемента", "item_many": "{{count}} элементов", "card_other": "Другая"}, "ru")[1], [])
        code, findings, report = self.pair(en, {"item_one": "{{count}} элемент", "item_other": "{{count}} элемента", "card_other": "Другая"}, "ru")
        self.assertEqual(findings, [("MEDIUM", "plural-forms")])
        self.assertIn("few, many", report["findings"][0]["message"])
        self.assertEqual(self.pair(en, {"item_other": "{{count}} 件", "card_other": "他"}, "ja")[1], [])
        self.assertEqual(self.pair(en, {"item_zero": "لا", "item_one": "x", "item_two": "y", "item_few": "{{count}} a", "item_many": "{{count}} b", "item_other": "{{count}} c", "card_other": "z"}, "ar")[1], [])

    def test_tags(self):
        en = {"x": "Read the <link>terms</link> and <b>accept</b>"}
        self.assertEqual(self.pair(en, {"x": "<link>Şartları</link> oku"}, "tr")[1], [])
        self.assertEqual(self.pair(en, {"x": "Şartları oku"}, "tr")[1], [("MEDIUM", "tags")])
        self.assertEqual(self.pair(en, {"x": "<link>Şartları<link> oku"}, "tr")[1], [("MEDIUM", "tags")])
        self.assertEqual(self.pair({"x": "Use <name> here"}, {"x": "Hier <name>"})[1], [])

    def test_damaged_files(self):
        broken = "Ge\u00c3\u00b6ffnet f\u00c3\u00bcr dich"
        code, findings, report = self.pair({"x": "Open for you"}, {"x": broken})
        self.assertEqual((code, findings), (1, [("HIGH", "mojibake")]))
        self.assertIn("\u00f6", report["findings"][0]["message"])
        self.assertEqual(self.pair({"x": "Open news feed"}, {"x": "Flux \u00ab Communaut\u00e9\u00a0\u00bb \u00c0\u00a0propos \u00c7\u2019do"}, "fr")[1], [])
        self.assertEqual(self.pair({"x": "a"}, "{\"x\": \"a\",}")[1], [("HIGH", "syntax")])
        self.assertEqual(self.pair({"x": "a"}, "{\"x\": \"b\", \"x\": \"c\"}")[1], [("MEDIUM", "duplicate-key")])
        self.assertEqual(self.pair({"x": "a"}, "\ufeff{\"x\": \"b\"}")[1], [("LOW", "encoding")])

    def test_source_and_layouts(self):
        files = {"public/locales/tr/common.json": {"a": "Merhaba {{ad}}"}, "public/locales/en/common.json": {"a": "Hello {{name}}"}}
        self.assertEqual(self.run_on(files)[1], [("HIGH", "placeholder")])
        report = self.run_on(files, "--source", "tr")[2]
        self.assertIn("en/common.json", report["findings"][0]["path"])
        code, output = call_main(tool, self.root / "app/public/locales/tr/common.json")
        self.assertEqual(code, 1, output)

    def test_nothing_to_compare(self):
        self.assertEqual(self.run_on({"package.json": {"name": "x"}, "data/is.json": {"a": "b"}, "data/it.json": {"a": "c"}})[0], 2)
        code, _, report = self.run_on({"src/locales/en.ts": "import a from './a';\nexport default merge(a, 'x');", "src/locales/de.ts": "export default make('de');"}, folder="scripts")
        self.assertEqual(code, 2)
        self.assertIn("no plain list of texts", report["not_checked"][0]["reason"])
        code, _, report = self.run_on({"locales/en/main.ftl": "a = b", "locales/de/main.ftl": "a = c"}, folder="fluent")
        self.assertEqual(code, 2)
        self.assertIn("Fluent files; there is no reader", report["not_checked"][0]["reason"])
        self.assertEqual(call_main(tool, self.root / "missing")[0], 2)


class OtherFormats(LocaleCase):
    def android(self, body):
        return f'<?xml version="1.0" encoding="utf-8"?>\n<!-- c -->\n<resources xmlns:tools="http://schemas.android.com/tools" xmlns:xliff="urn:x">\n{body}\n</resources>\n'

    def test_android(self):
        en = self.android('<string name="app" translatable="false">App</string>\n<string name="a">It\\\'s %1$s</string>\n<plurals name="n"><item quantity="one">%d day</item><item quantity="other">%d days</item></plurals>')
        good = self.android('<string name="a">C\\\'est %1$s</string>\n<plurals name="n"><item quantity="one">%d jour</item><item quantity="other">%d jours</item></plurals>')
        res = "src/main/res/values{}/strings.xml"
        self.assertEqual(self.run_on({res.format(""): en, res.format("-fr"): good, res.format("-night"): self.android("")})[:2], (0, []))
        bad = self.android('<string name="a">C\'est %1$d</string>\n<string name="a">x %1$s</string>\n<plurals name="n"><item quantity="one">%d jour</item></plurals>')
        found = self.run_on({res.format(""): en, res.format("-fr"): bad}, folder="b")[1]
        self.assertEqual(sorted(found), [("HIGH", "duplicate-key"), ("MEDIUM", "plural-forms")])
        found = self.run_on({res.format(""): en, res.format("-fr"): bad.replace('<string name="a">x %1$s</string>', "")}, folder="c")[1]
        self.assertEqual(sorted(found), [("HIGH", "apostrophe"), ("HIGH", "placeholder"), ("MEDIUM", "plural-forms")])
        entity = self.android("").replace("<!-- c -->", "<!DOCTYPE r [<!ENTITY a 'b'>]>")
        self.assertEqual(self.run_on({res.format(""): en, res.format("-de"): entity}, folder="d")[0], 2)

    def test_ios(self):
        en = '/* Title */\n"a" = "%1$@ sent %2$d files";\n"b" = "Say \\"hi\\"";\n'
        self.assertEqual(self.run_on({"en.lproj/L.strings": en, "tr.lproj/L.strings": '"a" = "%2$d dosya: %1$@";\n"b" = "Selam";\n'})[:2], (0, []))
        self.assertEqual(self.run_on({"en.lproj/L.strings": en, "tr.lproj/L.strings": '"a" = "%d dosya: %@";\n"b" = "Selam";\n'}, folder="b")[1], [("HIGH", "placeholder")])
        self.assertEqual(self.run_on({"en.lproj/L.strings": en, "tr.lproj/L.strings": '"a" = "x"\n"b" = "Selam";\n'}, folder="c")[1], [("HIGH", "syntax")])
        unit = lambda value: {"stringUnit": {"state": "translated", "value": value}}
        catalog = {"sourceLanguage": "en", "version": "1.0", "strings": {
            "Hello %@": {"localizations": {"pl": unit("Cześć %@"), "de": unit("Hallo")}},
            "%lld files": {"localizations": {"en": {"variations": {"plural": {"one": unit("%lld file"), "other": unit("%lld files")}}},
                                             "pl": {"variations": {"plural": {"one": unit("%lld plik"), "other": unit("%lld plików")}}}, "de": {"variations": {"plural": {"one": unit("%lld Datei"), "other": unit("%lld Dateien")}}}}},
            "Skip": {"shouldTranslate": False}}}
        self.assertEqual(self.run_on({"Localizable.xcstrings": catalog}, folder="d")[1], [("MEDIUM", "placeholder"), ("MEDIUM", "plural-forms")])

    def test_arb(self):
        en = {"@@locale": "en", "hi": "Hi {name}", "@hi": {"placeholders": {"name": {}}}, "n": "{n, plural, =1{one} other{{n} items}}"}
        self.assertEqual(self.run_on({"lib/l10n/app_en.arb": en, "lib/l10n/app_de.arb": {"@@locale": "de", "hi": "Hallo {name}", "n": "{n, plural, =1{eins} other{{n} Dinge}}"}})[:2], (0, []))
        self.assertEqual(self.run_on({"lib/l10n/app_en.arb": en, "lib/l10n/app_de.arb": {"hi": "Hallo {Name}", "n": "{n, plural, =1{eins}}"}}, folder="b")[1], [("HIGH", "icu-syntax"), ("HIGH", "placeholder")])

    def test_properties(self):
        en = "# c\ngreeting = Hello {0}, it''s {1}\nlong = one \\\n   two\n"
        self.assertEqual(self.run_on({"messages.properties": en, "messages_fr.properties": "greeting=Bonjour {0}, c''est {1}\nlong=un deux\n"})[:2], (0, []))
        code, findings, report = self.run_on({"messages.properties": en, "messages_fr.properties": "greeting=Bonjour {0}, c'est {1}\nlong=\\u0075n deux\n"}, folder="b")
        self.assertEqual(findings, [("HIGH", "placeholder")])
        self.assertIn("MessageFormat", report["findings"][0]["message"])
        (self.root / "c").mkdir()
        (self.root / "c/messages.properties").write_text("a = Open\n")
        (self.root / "c/messages_de.properties").write_bytes("a = \u00d6ffnen\n".encode("latin-1"))
        self.assertEqual(call_main(tool, self.root / "c")[0], 0)

    def test_po(self):
        head = 'msgid ""\nmsgstr ""\n"Language: pl\\n"\n"Plural-Forms: nplurals=3; plural=(n==1 ? 0 : 1);\\n"\n\n'
        plural = '#, python-format\nmsgid "%(n)d file"\nmsgid_plural "%(n)d files"\nmsgstr[0] "plik"\nmsgstr[1] "%(n)d pliki"\nmsgstr[2] "%(n)d plików"\n'
        name = "locale/pl/LC_MESSAGES/django.po"
        self.assertEqual(self.run_on({name: head + plural})[:2], (0, []))
        self.assertEqual(self.run_on({name: head + plural.replace('msgstr[2] "%(n)d plików"\n', "")}, folder="b")[1], [("HIGH", "plural-forms")])
        bad = '#, python-format\nmsgid "Hi %(name)s"\nmsgstr "Hej %(imie)s"\n\nmsgid "Bye"\nmsgstr ""\n\n#, fuzzy\nmsgid "Go"\nmsgstr "Stop"\n\n#~ msgid "old"\n#~ msgstr "x"\n'
        self.assertEqual(self.run_on({name: head + bad}, folder="c")[1], [("HIGH", "placeholder"), ("LOW", "missing-keys")])
        self.assertEqual(self.run_on({name: head + 'msgid "A"\nmsgstr "B"\n\nmsgid "A"\nmsgstr "C"\n'}, folder="d")[1], [("HIGH", "duplicate-key")])

    def test_rails_yaml(self):
        en = "en:\n  hello: \"Hi %{name}\"\n  files:\n    one: \"%{count} file\"\n    other: \"%{count} files\"\n  number:\n    delimiter: \",\"\n"
        good = "pl:\n  hello: Hej %{name}\n  files:\n    one: \"%{count} plik\"\n    few: \"%{count} pliki\"\n    many: \"%{count} plików\"\n    other: \"%{count} pliku\"\n  number:\n    delimiter: \"\"\n"
        self.assertEqual(self.run_on({"config/locales/en.yml": en, "config/locales/pl.yml": good})[:2], (0, []))
        bad = "pl:\n  hello: Hej %{imie}\n  files:\n    one: \"%{count} plik\"\n    other: \"%{count} plików\"\n  number:\n    delimiter: \"\"\n"
        self.assertEqual(self.run_on({"config/locales/en.yml": en, "config/locales/pl.yml": bad}, folder="b")[1], [("HIGH", "placeholder"), ("MEDIUM", "plural-forms")])


class Base(LocaleCase):
    def test_only_new_texts_and_hard_coded_ones(self):
        write(self.root, {"locales/en.json": '{\n  "a": "Old {{x}}",\n  "b": "Second"\n}\n', "locales/de.json": '{\n  "a": "Alt {{y}}"\n}\n', "src/A.tsx": "export const A = () => <p>Old text here</p>;\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")
        write(self.root, {"locales/en.json": '{\n  "a": "Old {{x}}",\n  "b": "Second",\n  "c": "Third text"\n}\n',
                          "src/A.tsx": "export const A = () => <p>Old text here</p>;\nexport const B = () => <input placeholder=\"Your full name\" aria-label={t('x')} />;\nexport const C = () => <code>npm install</code>;\n"})
        code, output = call_main(tool, self.root, "--base", "trunk", "--format", "json")
        found = [(f["rule"], f["message"][:24]) for f in json.loads(output)["findings"]]
        self.assertEqual((code, [f[0] for f in found]), (0, ["missing-keys", "hard-coded"]), output)
        self.assertTrue(found[0][1].startswith("1 of 3 texts"), output)
        self.assertEqual(call_main(tool, self.root, "--base", "nowhere")[0], 2)


class MoreFormats(LocaleCase):
    ANGULAR = '<?xml version="1.0"?>\n<xliff version="1.2" xmlns="urn:oasis:names:tc:xliff:document:1.2">\n<file source-language="en"%s original="ng"><body>\n%s\n</body></file></xliff>\n'

    def test_xliff(self):
        unit = '<trans-unit id="hi"><source>Hello <x id="INTERPOLATION"/></source>%s</trans-unit>\n<trans-unit id="n"><source>{VAR_PLURAL, plural, =1 {one} other {many}}</source>%s</trans-unit>'
        base = self.ANGULAR % ("", unit % ("", ""))
        ok = self.ANGULAR % (' target-language="de"', unit % ("<target>Hallo dall'<x id=\"INTERPOLATION\"/></target>", "<target>{VAR_PLURAL, plural, =1 {eins} other {viele}}</target>"))
        self.assertEqual(self.run_on({"src/locale/messages.xlf": base, "src/locale/messages.de.xlf": ok}, folder="a")[:2], (0, []))
        bad = self.ANGULAR % (' target-language="ru"', unit % ('<target>Привет <x id="NAME"/></target>', "<target>{VAR_PLURAL, plural, =1 {a} other {b}}</target>"))
        self.assertEqual(self.run_on({"src/locale/messages.ru.xlf": bad}, folder="b")[1], [("HIGH", "placeholder"), ("MEDIUM", "plural-forms")])  # without a base file too
        code, findings, report = self.run_on({"src/locale/messages.tr.xlf": ok.replace('id="hi"', "id=\u201chi\u201d")}, folder="c")
        self.assertEqual((code, findings), (1, [("HIGH", "syntax")]), report)
        new = '<xliff version="2.0" srcLang="en" trgLang="de"><file id="f"><unit id="hi"><segment><source>Hi <ph id="0" equiv="NAME"/></source><target>Hallo</target></segment></unit></file></xliff>'
        self.assertEqual(self.run_on({"i18n/messages.de.xlf": new}, folder="d")[1], [("MEDIUM", "placeholder")])

    def test_resx(self):
        text = '<root><data name="a" xml:space="preserve"><value>%s</value></data><data name="icon" type="System.Drawing.Icon"><value>x</value></data></root>'
        self.assertEqual(self.run_on({"Strings.resx": text % "Hello {0}", "Strings.de.resx": text % "Hallo {1}"}, folder="a")[1], [("HIGH", "placeholder")])
        self.assertEqual(self.run_on({"Strings.resx": text % "Hello {0:N2}", "Strings.de.resx": text % "{0} hallo"}, folder="b")[:2], (0, []))

    def test_objects_in_typescript(self):
        en = "import type { T } from './t';\nconst n = 3;\nexport default {\n  hi: 'Hello {name}', // greeting\n  'a-b': `It\\'s fine`,\n  nav: { home: \"Ho\" + 'me', count: (n: number) => `${n} files` },\n} satisfies T;\n"
        self.assertEqual(self.run_on({"src/locales/en.ts": en, "src/locales/de.ts": "export default { hi: 'Hallo {name}', 'a-b': 'Gut', nav: { home: 'Start', count: (n) => `${n} Dateien` } };"}, folder="a")[:2], (0, []))
        code, findings, report = self.run_on({"src/locales/en.ts": en, "src/locales/de.ts": "export const de = {\n  hi: 'Hallo {vorname}',\n  nav: { home: 'Start' },\n};"}, folder="b")
        self.assertEqual(findings, [("HIGH", "placeholder"), ("LOW", "missing-keys")])
        self.assertEqual(report["findings"][0]["line"], 2)
        self.assertIn("`a-b`, `nav.count`", report["findings"][1]["message"])
        spread = self.run_on({"src/locales/en.ts": en, "src/locales/de.ts": "import en from './en';\nexport default { ...en, hi: 'Hallo {name}' };"}, folder="c")
        self.assertEqual(spread[:2], (0, []))  # the spread fills the rest

    def test_names_such_as_enUS(self):
        en = "const enUS = {\n  hi: 'Hello {name}',\n  date: 'yyyy-MM-dd HH:mm:ss',\n}\nexport default enUS\n"
        files = {"src/locales/enUS.ts": en, "src/locales/deDE.ts": en.replace("Hello", "Hallo").replace("enUS", "deDE"), "src/locales/frFR.ts": en.replace("Hello {name}", "Bonjour {nom}")}
        self.assertEqual(self.run_on(files)[1], [("HIGH", "placeholder")])

    def test_laravel(self):
        en = "<?php\nreturn [\n  'welcome' => 'Welcome, :name',\n  'cart' => ['n' => ':count item|:count items'],\n  'time' => 'It is 10:30',\n];\n"
        self.assertEqual(self.run_on({"lang/en/shop.php": en, "lang/ja/shop.php": "<?php\nreturn array(\n  'welcome' => ':nameさん',\n  'cart' => array('n' => \":count 個\"),\n  'time' => '10:30です',\n);\n"}, folder="a")[:2], (0, []))
        code, findings, report = self.run_on({"lang/en/shop.php": en, "lang/de/shop.php": en.replace(":name", ":vorname").replace("Welcome", "Willkommen")}, folder="b")
        self.assertEqual(findings[0], ("HIGH", "placeholder"))
        self.assertIn("The source has :name", report["findings"][0]["message"])

    def test_android_arrays(self):
        text = "<resources><string-array name='days'>%s</string-array></resources>"
        three, two = "<item>Mon</item><item>Tue</item><item>Wed</item>", "<item>Mo</item><item>Di</item>"
        self.assertEqual(self.run_on({"res/values/strings.xml": text % three, "res/values-de/strings.xml": text % two}, folder="a")[1], [("MEDIUM", "array-length")])
        self.assertEqual(self.run_on({"res/values/strings.xml": text % three, "res/values-de/strings.xml": text % (two + "<item>Mi</item>")}, folder="b")[:2], (0, []))

    def test_i18next_nested_text(self):
        en = {"name": "Shop", "hi": "Welcome to $t(name)", "n_one": "{{count}} item", "n_other": "{{count}} items"}
        self.assertEqual(self.pair(en, {**en, "hi": "Willkommen bei $t(laden)"})[1], [("HIGH", "placeholder")])
        self.assertEqual(self.pair(en, {**en, "hi": "$t(name), willkommen"})[1], [])


if __name__ == "__main__":
    unittest.main()
