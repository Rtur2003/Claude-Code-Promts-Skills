"""The shared readers on input that nobody writes by hand: no quadratic time, no crash that a caller does not expect."""

import json
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared"))

import apei_code  # noqa: E402
import apei_yaml  # noqa: E402
import code_values  # noqa: E402
import doctext  # noqa: E402
import facts  # noqa: E402
import lexcode  # noqa: E402
import notebook_cells  # noqa: E402
import plaintext  # noqa: E402
import tables  # noqa: E402


class Time(unittest.TestCase):
    def fast(self, function, text):
        """Quadratic code takes many times as long here: each of these inputs once took between 6 seconds and minutes."""
        start = time.process_time()
        function(text)
        self.assertLess(time.process_time() - start, 4)

    def test_long_runs(self):
        size = 40_000
        for name, function, text in (
                ("digits", facts.words_against_figures, "1" * size), ("spaces after a figure", facts.words_against_figures, "5" + " " * size + "x"), ("number words", facts.words_against_figures, "bir " * (size // 4)),
                ("a cell", tables.readings, "x" + " " * size + "y"), ("a YAML value", apei_yaml.load_all, "a: x" + " " * size + "y"), ("quotes in TeX", plaintext._tex, "`" * size),
                ("chained assignment", code_values.read_js, "const x = " + "a = " * (size // 4)), ("PHP string", lambda t: lexcode.tokenize(t, "php"), '$x = "' + "${" * (size // 2)),
                ("quotes in C#", lambda t: list(apei_code.tokenize(t, "csharp")), '"' * size)):
            with self.subTest(name):
                self.fast(function, text)

    def test_brackets_and_dots_in_a_document(self):
        for text in ("[" * 40_000, "x" + "." * 40_000):
            self.fast(lambda t: doctext.add_plain(doctext.Document("a.md"), 1, t, True, [], [], 0), text)


class SameResult(unittest.TestCase):
    """The limits must not change what ordinary text gives."""

    def test_words_and_figures(self):
        self.assertEqual([(v, f) for _, v, f in facts.words_against_figures("a fee of five thousand dollars ($6,000) and twenty (20) days")], [(5000, "6,000")])
        self.assertEqual([(v, f) for _, v, f in facts.words_against_figures("Bedel: 5.500,00 TL (yalnız beş bin dört yüz TL)")], [(5400, "5.500,00")])

    def test_yaml(self):
        self.assertEqual(apei_yaml.load("a: x  y   # note\nb: 'c#d'\nc: e#f\n"), {"a": "x  y", "b": "c#d", "c": "e#f"})
        digits = "7" * 5000
        self.assertEqual(apei_yaml.load(f"a: {digits}\nb: 12\n"), {"a": digits, "b": 12})

    def test_tex_quotes(self):
        self.assertEqual(plaintext._tex("``one'' and ``two'' and ``open")[0].text, "\u201cone\u201d and \u201ctwo\u201d and ``open")

    def test_chained_assignment(self):
        module = code_values.read_js("let a, b\na = b = { model: 'x' }\ncall(a)\n")
        self.assertEqual(module.reader.end_of(5), module.reader.end_of(7))

    def test_numbers(self):
        self.assertEqual(tables.readings("1.234,50 TL"), {",": tables.Decimal("1234.50")})

    def test_php_and_csharp_strings(self):
        self.assertTrue(any(t.text == "name" or t.text == "$name" for t in lexcode.tokenize('$x = "a ${name} b";', "php") for t in [t, *(t.inner or [])]))
        kinds = [kind for kind, *_ in apei_code.tokenize('var a = """x""" + 1;', "csharp")]
        self.assertEqual(kinds.count("string"), 1)


class Nesting(unittest.TestCase):
    def test_a_notebook(self):
        # How deep Python reads before it gives up depends on the build, so it says too deep or cut off. This text is both.
        with self.assertRaises((notebook_cells.NotebookError, json.JSONDecodeError)):
            notebook_cells.read_ipynb('{"cells": ' + "[" * 100_000)


if __name__ == "__main__":
    unittest.main()
