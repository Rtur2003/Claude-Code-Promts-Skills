"""Tests for the reuse-check skill of the quality pack."""

import importlib.util
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, call_main, write

FOLDER = Path(__file__).resolve().parent.parent / "plugins" / "apei-quality" / "skills" / "reuse-check" / "scripts"


def load():
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("quality_find_reuse", FOLDER / "find_reuse.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(FOLDER))


tool = load()
BODY = """    total = 0
    for item in items:
        if item.kind == "gift" and not item.paid:
            continue
        price = item.price * item.count
        if price < 0:
            raise ValueError(item.name)
        total += price - discount(item, price)
    if total > limit:
        total = limit + fee(total)
    return round(total, 2)
"""


def names(path, text):
    return [(d.owner, d.name, d.parameters) for d in tool.definitions(text, tool.language_of(path)) if d.kind == "function"]


class Definitions(unittest.TestCase):
    def test_every_language(self):
        cases = {
            "a.py": ("class A:\n    def b(self, x): ...\nasync def c(a, *, d=1): ...\n", [("A", "b", 2), ("", "c", 2)]),
            "a.ts": ("export async function a<T>(x: T, y = [1, 2]) {}\nconst b = (x: number): string => { if (x) { f(x); } return ''; };\nclass C { get(x) { g(x); } }\n"
                     "const d = g(x);\nlet e = async z => z;\n", [("", "a", 2), ("", "b", 1), ("C", "get", 1), ("", "e", 0)]),
            "a.go": ("func A(x, y int) (int, error) {\n\tb(x)\n}\nfunc (s *Store) Get(k string) string {\n}\n", [("", "A", 2), ("Store", "Get", 1)]),
            "a.rs": ("impl<T> Show for Item<T> {\n    pub fn new(a: u8) -> Self { go(a) }\n}\nfn b(f: fn(u8) -> u8) {}\n", [("Item", "new", 1), ("", "b", 1)]),
            "A.java": ("public class A {\n  A(int x) {}\n  public static List<String> b(int x, int y) throws E { return c(x); }\n  int d = e(1);\n}\n", [("A", "b", 2)]),
            "a.kt": ("private fun String.a(x: Int): Int = x\nclass B { fun c() { d() } }\n", [("", "a", 1), ("B", "c", 0)]),
            "a.cs": ("class A { int B(int x) => x; void C() { D(1); } }\n", [("A", "B", 1), ("A", "C", 0)]),
            "a.rb": ("module A\n  class B\n    def self.c(x, y = 1)\n      d(x)\n    end\n    def e?\n    end\n  end\nend\ndef f; end\n", [("B", "c", 2), ("B", "e?", 0), ("", "f", 0)]),
            "a.php": ("<?php\nuse function strlen;\nfunction a($x) {}\nclass B { public function c() { d(); } }\n", [("", "a", 1), ("B", "c", 0)]),
            "a.swift": ("struct A { func b(_ x: Int) -> Int { c(x) } }\n", [("A", "b", 1)]),
            "a.sol": ("contract A { function b(uint x) public view returns (uint) { c(x); } }\n", [("A", "b", 1)]),
            "a.cpp": ("int a(int x) {\n  b(x);\n  return x;\n}\n", [("", "a", 1)]),
        }
        for path, (text, expected) in cases.items():
            with self.subTest(path):
                self.assertEqual([d for d in names(path, text) if d[0] != "?"], expected)


class Reuse(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "my projekt ü"
        write(self.root, {"src/cart.py": f"def cart_total(items, limit):\n{BODY}", "src/use.py": "from cart import cart_total\nprint(cart_total([], 1))\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def check(self, *args):
        return call_main(tool, "--root", self.root, *args)

    def test_index(self):
        write(self.root, {"src/date.py": "class _D:\n    def _x(self): ...\ndef parse_date(text: str) -> int:\n    return 1\n", "tests/test_a.py": "def nope(): ...\n",
                          "src/lib.rs": "fn go() {}\n#[test]\nfn hidden() {}\n#[cfg(test)]\nmod tests {\n    fn hidden_too() {}\n}\n"})
        status, output = self.check("--index", ".")
        self.assertEqual(status, 0, output)
        self.assertIn("src/cart.py\n  1: def cart_total(items, limit)\n", output)
        self.assertIn("  3: def parse_date(text: str) -> int", output)
        for word in ("nope", "hidden", "_x"):
            self.assertNotIn(word, output)
        status, output = self.check("--index", "src", "--match", "DATE")
        self.assertNotIn("cart_total", output)
        self.assertIn("parse_date", output)
        self.assertIn("more lines. Narrow", self.check("--index", "src", "--lines", "2")[1])
        self.assertEqual(self.check("--index", "gone")[0], 2)
        write(self.root, {"text/a.md": "x"})
        self.assertEqual(self.check("--index", "text")[0], 2)

    def test_copied_block(self):
        write(self.root, {"src/order.py": f"import cart\n\n\ndef order_total(items, limit):\n{BODY}\nprint(order_total)\n"})
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertRegex(output, r"src/order\.py:\d+  \[copied-block\] Lines 4-15 are almost the same code as src/cart\.py:1-12 \(80 tokens, 99% equal\)")
        self.assertEqual(self.check("--min-tokens", "300")[1].count("copied-block"), 0)

    def test_copy_with_other_names_and_on_a_branch(self):
        renamed = BODY
        for old, new in (("total", "amount"), ("item.", "row."), (" item ", " row "), ("(item", "(row")):
            renamed = renamed.replace(old, new)
        write(self.root, {"src/order.py": f"def invoice(items, limit):\n{renamed}\nprint(invoice)\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "work")
        self.assertEqual(self.check()[0], 2)  # nothing uncommitted
        status, output = self.check("--base", "HEAD~1", "--min-tokens", "50")
        self.assertIn("the same code with other names as src/cart.py", output)

    def test_moved_code_and_look_alikes_are_not_copies(self):
        (self.root / "src/cart.py").unlink()
        rows = "".join(f"    ('name {n}', {n}, 'x', [1, 2]),\n" for n in range(60))
        imports = "".join(f"import module_{n}\n" for n in range(60))
        write(self.root, {"src/basket.py": f"def cart_total(items, limit):\n{BODY}", "src/a.py": imports + f"A = [\n{rows}]\n", "src/b.py": imports + f"B = [\n{rows}]\n",
                          "tests/test_one.py": f"def one(items, limit):\n{BODY}", "src/pay_pb2.py": f"def two(items, limit):\n{BODY}"})
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertNotIn("copied-block", output)

    def test_copy_inside_one_file(self):
        write(self.root, {"src/new.py": f"def one(items, limit):\n{BODY}\n\ndef two(items, limit):\n{BODY}\nprint(one, two)\n"})
        output = self.check()[1]
        self.assertIn("src/cart.py", output)
        self.assertEqual(output.count("[copied-block]"), 2)

    def test_unused_function(self):
        write(self.root, {
            "src/a.py": "import x\n\ndef _lost(a):\n    return a\n\ndef open_name(a):\n    return a\n\ndef used(a):\n    return a\n\n@x.route('/')\ndef page():\n    return 1\n\ndef main():\n    pass\n",
            "templates/a.html": "{{ used(1) }}\n",
            "src/b.ts": "function helper(a) { return a; }\nexport function shared(a) { return a; }\nfunction kept() {}\nkept();\n"})
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertIn("MEDIUM src/a.py:3  [unused-function]", output)
        self.assertIn("LOW    src/a.py:6  [unused-function]", output)
        self.assertIn("MEDIUM src/b.ts:1  [unused-function]", output)
        self.assertIn("LOW    src/b.ts:2  [unused-function]", output)
        self.assertEqual(output.count("[unused-function]"), 4)
        self.assertEqual(self.check("--strict")[0], 1)

    def test_a_folder_name_does_not_hide_unused_functions(self):
        for number, folder in enumerate(("src", "app", "services/api", "commands")):
            write(self.root, {f"{folder}/m{number}.py": f"def _hidden_{number}(a):\n    return a\n\ndef notify_{number}(a):\n    return a\n\n@router.get('/')\ndef page_{number}():\n    return 1\n"})
        write(self.root, {"web/app/page.tsx": "export default function Shop() { return null; }\nfunction lostHelper(a) { return a; }\nexport function generateMetadata() {}\n"})
        output = self.check("--limit", "0")[1]
        self.assertEqual(output.count("MEDIUM"), 5, output)  # _hidden_0 to 3, and lostHelper: a route file does not export it
        self.assertEqual(output.count("LOW "), 4, output)
        self.assertIn("6 new function(s) that nothing mentions are not listed as unused", output)
        self.assertIn("`Shop` (web/app/page.tsx:1)", output)
        for quiet in ("page_1`", "`generateMetadata` except"):
            self.assertNotIn(f"{quiet} except", output)

    def test_no_note_when_everything_is_called(self):
        write(self.root, {"src/a.py": "@app.task\ndef job():\n    return 1\n\nprint(job())\n"})
        self.assertNotIn("not listed as unused", self.check()[1])

    def test_edited_function_is_not_new(self):
        write(self.root, {"src/use.py": "x = 1\n"})
        self.git("commit", "-qam", "unused now")
        write(self.root, {"src/cart.py": f"def cart_total(items, limit=5):\n{BODY}"})
        self.assertNotIn("unused-function", self.check()[1])

    def test_same_name(self):
        write(self.root, {"src/order.py": "def cart_total(rows, cap):\n    return sum(rows)\n\n\ndef total(x):\n    return x\n", "src/more.py": "def total(x):\n    return cart_total(x, total)\n"})
        output = self.check()[1]
        self.assertIn("src/order.py:1  [same-name-exists] A function `cart_total` with the same number of parameters already exists at src/cart.py:1", output)
        self.assertEqual(output.count("same-name-exists"), 1)

    def test_allow_and_json(self):
        write(self.root, {"src/a.py": "# apei-allow: called by the plugin host\ndef _hook_in(a):\n    return a\n"})
        data = json.loads(self.check("--format", "json")[1])
        self.assertEqual((data["findings"], len(data["allowed"])), ([], 1))

    def test_could_not_check(self):
        self.assertEqual(self.check()[0], 2)
        self.assertEqual(self.check("--base", "nowhere")[0], 2)
        write(self.root, {"readme.md": "x\n"})
        self.assertEqual(self.check()[0], 2)
        plain = self.root.parent / "plain"
        write(plain, {"a.py": "def f(): ...\n"})
        self.assertEqual(call_main(tool, "--root", plain)[0], 2)
        self.assertEqual(call_main(tool, "--root", plain, "--index", ".")[0], 0)

    def test_repetitive_input_stays_fast(self):
        line = "    if a:\n        b(c)\n"
        write(self.root, {"src/a.py": "def f(a, b, c):\n" + line * 3000})
        started = time.monotonic()
        self.check()
        self.assertLess(time.monotonic() - started, 15)


    def test_many_new_files_of_one_shape(self):
        words = "price count total user order item stock label value state index cache".split()
        for number in range(300):
            lines = "".join(f"    {words[(number * n) % 12]} = {words[(number + n) % 12]}.{words[(n * 5) % 12]}({number * n})\n    if {words[n]} > {n}:\n        return {words[(n + 3) % 12]}\n" for n in range(1, 9))
            write(self.root, {f"src/m{number % 9}/a{number}.py": "".join(f"def f{number}_{k}(a, b):\n{lines}\n" for k in range(2))})
        started = time.monotonic()
        status, output = self.check()
        self.assertEqual(status, 0, output)
        self.assertIn("600 new top-level functions", output)
        self.assertLess(time.monotonic() - started, 30)


ORDER = """import db
TAX = 0.19

class OrderService:
    def __init__(self, store):
        self.store = store

    def find(self, order_id):
        \"\"\"Find an order.\"\"\"
        order = self.store.get("orders", order_id)
        if order is None:
            raise KeyError(order_id)
        return order

    def lines(self, order):
        names = []
        for item in order.items:
            names.append(item.name)  # one by one
        return names

    def total(self, order):
        return round(order.net * (1 + TAX), 2)

    def cancel(self, order):
        if order.shipped:
            raise ValueError("shipped")
        order.state = "cancelled"
        self.store.save(order)

    def rounded(self, value):
        return round_up(value, 2)

    def reorder(self, order):
        self.store.add(order)
"""


class Compare(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "zwei dienste"
        bill = ORDER.replace("reorder", "again").replace("order", "invoice").replace("Order", "Invoice")
        for old, new in (("0.19", "0.07"), ("Find an", "Get the"), ("  # one by one", ""), ("shipped", "paid"), ("round_up", "round_down"),
                         ("for item in", "for row in"), ("item.name", "row.name")):
            bill = bill.replace(old, new)
        bill = bill[:bill.index("    def again")] + "    def remind(self, invoice):\n        self.store.mail(invoice.email)\n"
        write(self.root, {"order_service.py": ORDER, "invoice_service.py": bill})

    def compare(self, one, two, *args):
        code, output = call_main(tool, "--root", self.root, "--compare", one, two, "--format", "json", *args)
        return code, json.loads(output)

    def test_what_is_equal_and_what_is_not(self):
        code, data = self.compare("order_service.py", "invoice_service.py")
        self.assertEqual((code, data["same_word"]), (0, [["order", "invoice"]]))
        status = {p["left"]["name"].split(".")[1]: p for p in data["pairs"]}
        self.assertEqual({n: p["status"] for n, p in status.items()}, {
            "__init__": "equal", "find": "equal", "lines": "other local names", "total": "equal", "cancel": "different in places", "rounded": "different in places"})
        self.assertEqual(status["lines"]["differences"], ["item -> row"])
        self.assertIn("`TAX`, which differs", status["total"]["differences"][0])  # equal text, another tax rate
        self.assertEqual(status["cancel"]["differences"][0], "- 25: if order.shipped:")
        self.assertIn("+ 31: return round_down(value, 2)", status["rounded"]["differences"])
        self.assertEqual([p["name"] for p in data["only_left"] + data["only_right"]], ["OrderService.reorder", "InvoiceService.remind"])
        self.assertEqual([o["text"] for o in data["outside"]], ["TAX = 0.19", "TAX = 0.07"])

    def test_text_output_and_a_given_word(self):
        code, output = call_main(tool, "--root", self.root, "--compare", "order_service.py", "invoice_service.py", "--rename", "order=invoice")
        self.assertEqual(code, 0, output)
        for part in ("3 equal, 1 equal but for variable names, 2 different in places", "Read as the same word: `order` and `invoice`", "ONLY IN", "DIFFERENT IN PLACES"):
            self.assertIn(part, output)

    def test_folders_and_other_languages(self):
        shop = "import { a } from 'a';\nexport const orderApi = {\n  load(id: string) { return fetch(`/orders/${id}`); },\n  drop(id: string) { return a(id); },\n};\n" \
               "export function sum(xs: number[]) { return xs.reduce((a, b) => a + b, 0); }\nclass P { delete(o: X) { return this.go(o); } }\n"
        write(self.root, {"order/api.ts": shop, "invoice/api.ts": shop.replace("order", "invoice").replace("a(id)", "a(id, true)"), "order/api.test.ts": "function only() { return 1; }\n",
                          "go/a.go": "package a\n\nfunc A(x int) int {\n\treturn x + 1\n}\n"})
        data = self.compare("order", "invoice")[1]
        self.assertEqual([(p["left"]["name"], p["status"]) for p in data["pairs"]],
                         [("orderApi.load", "equal"), ("orderApi.drop", "different in places"), ("sum", "equal"), ("P.delete", "equal")])
        code, data = self.compare("order", "go")
        self.assertEqual(code, 2)

    def test_same_name_is_not_the_same_job(self):
        write(self.root, {"a.py": "def load(path):\n    with open(path) as f:\n        return f.read()\n", "b.py": "def load(rows, size):\n    for row in rows:\n        size += len(row) * 2\n    print(size)\n    return [size]\n"})
        data = self.compare("a.py", "b.py")[1]
        self.assertEqual([p["status"] for p in data["pairs"]], ["different code"])

    def test_not_comparable(self):
        write(self.root, {"x.md": "x", "broken.py": "def (\n", "one/a.py": "def a(): ...\n"})
        for pair in (("gone.py", "order_service.py"), ("order_service.py", "order_service.py"), ("one", "order_service.py"), ("x.md", "order_service.py"), ("broken.py", "order_service.py")):
            code, output = call_main(tool, "--root", self.root, "--compare", *pair)
            self.assertEqual(code, 2, output)
            self.assertIn("NOT CHECKED", output)

    def test_words(self):
        change = tool.compare_code.replacer([("order", "invoice"), ("entry", "row")])
        self.assertEqual([change(t) for t in ("newOrders", "NEW_ORDER", "OrderService", "OrderSKU", "reorder", "border", "ordered", "entries")],
                         ["newInvoices", "NEW_INVOICE", "InvoiceService", "InvoiceSKU", "reorder", "border", "ordered", "rows"])


if __name__ == "__main__":
    unittest.main()
