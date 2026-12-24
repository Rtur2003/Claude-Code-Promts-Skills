"""Tests for the part of diff-integrity that pairs removed assertions with what took their place. No network, standard library only."""

import unittest

from test_diff_integrity import edit, file_diff
from test_scripts import load

HIGH, MEDIUM, LOW, QUIET = "HIGH", "MEDIUM", "LOW", None
CASE = {  # a test that holds the edited line, by language
    ".ts": ("a.test.ts", ["it('totals', () => {"], ["})"]),
    ".mjs": ("a.test.mjs", ["it('totals', () => {"], ["})"]),
    ".py": ("tests/test_a.py", ["def test_total():"], ["", "def test_other():", "    assert other() == 1"]),
    ".go": ("a_test.go", ["func TestTotal(t *testing.T) {"], ["}"]),
    ".rs": ("tests/a.rs", ["#[test]", "fn total() {"], ["}"]),
    ".rb": ("spec/cart_spec.rb", ["  it 'totals' do"], ["  end"]),
    ".java": ("src/test/java/CartTest.java", ["    @Test", "    void totals() {"], ["    }"]),
    ".kt": ("src/test/kotlin/CartTest.kt", ["    @Test", "    fun totals() {"], ["    }"]),
    ".cs": ("tests/CartTests.cs", ["    [Fact]", "    public void Totals()", "    {"], ["    }"]),
    ".php": ("tests/CartTest.php", ["    public function testTotals(): void", "    {"], ["    }"]),
    ".cc": ("tests/cart_test.cc", ["TEST(Cart, Totals) {"], ["}"]),
    ".swift": ("Tests/CartTests.swift", ["    func testTotals() {"], ["    }"]),
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load("diff-integrity", "check_diff.py")

    def findings(self, diff, messages=()):
        return self.tool.analyze(self.tool.parse(diff), messages=messages)[0]

    def top(self, diff, messages=()):
        found = self.findings(diff, messages)
        level = next((s for s in (HIGH, MEDIUM, LOW) if any(f["severity"] == s for f in found)), None)
        return level, {f["rule"] for f in found if f["severity"] == level}

    def replaced(self, suffix, old, new, indent="    "):
        path, before, after = CASE[suffix]
        lines = lambda value: [indent + line for line in ([value] if isinstance(value, str) else value)]
        return edit(path, before, lines(old), lines(new), after)


class Weaker(Base):
    def test_exact_checks_that_accept_nearly_everything_are_high(self):
        for suffix, old, new in (
            (".ts", "expect(price(cart)).toBe(42)", "expect(price(cart)).toBeGreaterThan(0)"),
            (".ts", "expect(price(cart)).toBe(42)", "expect(price(cart)).not.toBe(0)"),
            (".ts", "expect(price(cart)).toBe(42)", "expect(price(cart)).toBeTruthy()"),
            (".ts", "expect(items).toHaveLength(2)", "expect(items.length).toBeGreaterThanOrEqual(0)"),
            (".ts", "expect(user.name).toBe('Ada')", "expect(user.name).toEqual(expect.anything())"),
            (".ts", "await expect(page.locator('.total')).toHaveText('42')", "await expect(page.locator('.total')).toBeVisible()"),
            (".ts", "expect(total).to.equal(42)", "expect(total).to.exist"),
            (".ts", "expect(price(cart)).toBe(0)", "expect(price(cart)).toBeDefined()"),  # 0, false, and [] are defined
            (".ts", "expect(price(cart)).toBe(0)", "expect(price(cart)).not.toBeNull()"),
            (".ts", "expect(find('x')).toEqual([])", "expect(find('x')).toBeTruthy()"),
            (".mjs", "assert.equal(status, 401)", "assert.ok(status)"),
            (".py", "assert find('x') == []", "assert find('x') is not None"),
            (".mjs", "assert.strictEqual(getPort(), 5097)", "assert.ok(getPort())"),
            (".mjs", "assert.equal(items.length, 3)", "assert.ok(items.length > 0)"),
            (".py", "assert price([1]) == 42", "assert price([1]) > 0"),
            (".py", 'assert price([1]) == Decimal("3.35")', "assert price([1]) > 0"),
            (".py", "assert price([1]) == 42", "assert price([1])"),
            (".py", "self.assertEqual(price(), 42)", "self.assertIsNotNone(price())"),
            (".go", "assert.Equal(t, 42, Price(cart))", "assert.NotNil(t, Price(cart))"),
            (".go", "require.Equal(t, 42, Price(cart))", "require.True(t, Price(cart) > 0)"),
            (".rs", "assert_eq!(a.balance(), 4);", "assert!(a.balance() > 0);"),
            (".rb", "expect(cart.total).to eq(42)", "expect(cart.total).not_to be_nil"),
            (".rb", "assert_equal 42, cart.total", "assert cart.total"),
            (".java", "assertEquals(42, cart.total());", "assertNotNull(cart.total());"),
            (".java", "assertThat(cart.total()).isEqualTo(42);", "assertThat(cart.total()).isPositive();"),
            (".kt", "assertEquals(42, cart.total())", "assertTrue(cart.total() > 0)"),
            (".cs", "Assert.Equal(42, cart.Total());", "Assert.True(cart.Total() > 0);"),
            (".cs", "Assert.That(cart.Total(), Is.EqualTo(42));", "Assert.That(cart.Total(), Is.Not.Null);"),
            (".cs", "cart.Total().Should().Be(42);", "cart.Total().Should().NotBeNull();"),
            (".php", "$this->assertSame(42, $cart->total());", "$this->assertNotNull($cart->total());"),
            (".cc", "EXPECT_EQ(total(cart), 42);", "EXPECT_GT(total(cart), 0);"),
            (".swift", "XCTAssertEqual(cart.total(), 42)", "XCTAssertNotNil(cart.total())"),
        ):
            with self.subTest(old=old, new=new):
                level, rules = self.top(self.replaced(suffix, old, new))
                self.assertEqual(rules, {"vaguer-assertion"})
                self.assertIn(level, (HIGH,) if "isPositive" not in new else (HIGH, MEDIUM))

    def test_checks_that_say_less_are_medium(self):
        for suffix, old, new in (
            (".ts", "expect(price(cart)).toBe(42)", "expect(price(cart)).toBeGreaterThan(10)"),
            (".ts", "expect(price([])).toBe(0)", "expect(() => price([])).not.toThrow()"),
            (".ts", "expect(build()).toEqual({ a: 1, b: 2 })", "expect(build()).toMatchObject({ a: 1 })"),
            (".ts", "expect(build()).toEqual({ id: 7, name: 'x' })", "expect(build()).toEqual(expect.objectContaining({ id: 7 }))"),
            (".ts", "expect(build()).toEqual({ id: 7 })", "expect(build()).toEqual({ id: expect.any(Number) })"),
            (".ts", 'expect(label()).toBe("$19.99")', 'expect(label()).toContain("19")'),
            (".ts", 'expect(label()).toContain("$19.99 a month")', 'expect(label()).toContain("19")'),
            (".ts", "expect(() => parse(x)).toThrow(TypeError)", "expect(() => parse(x)).toThrow()"),
            (".ts", "expect(send).toHaveBeenCalledWith('hello', 3)", "expect(send).toHaveBeenCalledTimes(1)"),
            (".mjs", "assert.throws(() => parse(x), /bad input/)", "assert.throws(() => parse(x))"),
            (".py", 'with pytest.raises(ValueError, match="bad input"):', "with pytest.raises(ValueError):"),
            (".py", "with self.assertRaisesRegex(ValueError, 'bad'):", "with self.assertRaises(ValueError):"),
            (".py", "assert set(names()) == {'a', 'b'}", "assert set(names()) <= {'a', 'b', 'c'}"),
            (".py", "assert load() is not None and not load().stale", "assert load() is not None"),
            (".go", "assert.ErrorIs(t, Pay(), ErrLimited)", "assert.Error(t, Pay())"),
            (".rs", "assert_eq!(pay(), Err(Limited { left: 2 }));", "assert!(pay().is_err());"),
            (".rb", "expect { pay }.to raise_error(Limited, 'slow down')", "expect { pay }.to raise_error"),
            (".java", "assertThrows(LimitException.class, () -> pay());", "assertThrows(Exception.class, () -> pay());"),
            (".cs", "Assert.Throws<LimitException>(() => Pay());", "Assert.ThrowsAny<Exception>(() => Pay());"),
        ):
            with self.subTest(old=old, new=new):
                level, rules = self.top(self.replaced(suffix, old, new))
                self.assertTrue(level in (HIGH, MEDIUM) and rules <= {"vaguer-assertion", "weakened-test"}, (level, rules))
                if "is_err" not in new and "stale" not in old:
                    self.assertEqual(level, MEDIUM)

    def test_an_assertion_over_several_lines(self):
        diff = edit("a.test.ts", ["it('a', () => {", "  expect("], ["    price(cart),", "  ).toBe(42)"], ["    price(cart),", "  ).toBeDefined()"], ["})"])
        self.assertEqual(self.top(diff), (HIGH, {"vaguer-assertion"}))
        java = self.replaced(".java", ["assertEquals(", "    42,", "    cart.total());"], ["assertNotNull(", "    cart.total());"])
        self.assertEqual(self.top(java), (HIGH, {"vaguer-assertion"}))

    def test_changes_that_do_not_say_less(self):
        for suffix, old, new in (
            (".ts", "expect(find('x')).toBeNull()", "expect(find('x')).toBeTruthy()"),  # the behavior is the opposite now
            (".ts", "expect(find('x')).toBeUndefined()", "expect(find('x')).toBeDefined()"),
            (".ts", "expect(price(cart)).toBe(0)", "expect(price(cart)).toBeTruthy()"),
            (".ts", "expect(items).toHaveLength(0)", "expect(items.length).toBeGreaterThan(0)"),
            (".ts", "expect(tries).toBe(2)", "expect(tries).toBeGreaterThanOrEqual(3)"),
            (".ts", "expect(build()).toEqual({ id: 1 })", "expect(build()).toMatchObject({ id: 1, name: 'x', tags: [] })"),
            (".ts", "expect(ok(x)).toBe(true)", "expect(ok(x)).toBeTruthy()"),
            (".ts", "expect(price(cart)).toBeDefined()", "expect(price(cart)).toBe(42)"),
            (".ts", ["expect(total).toBe(42)", "expect(cart.items).toHaveLength(2)"], "expect({ total, items: cart.items }).toMatchInlineSnapshot(`{ total: 42 }`)"),
            (".py", "assert find() == []", "assert not find()"),
            (".py", "assert len(find()) == 0", "assert len(find()) > 0"),
            (".py", "self.assertEqual(price(), 42)", "assert price() == 42"),
            (".py", "assert a() == 1 and b() == 2", ["assert a() == 1", "assert b() == 2"]),
            (".py", ["user = load()", "assert user is not None", "assert user.name == 'Ada'"], ["user = load()", "assert user.name == 'Ada'"]),
            (".go", "if got := Price(cart); got != 42 {", "if got := Price(cart); 42 != got {"),
            (".java", "assertEquals(42, cart.total());", "assertThat(cart.total()).isEqualTo(42);"),
            (".cs", "Assert.AreEqual(42, cart.Total());", "Assert.That(cart.Total(), Is.EqualTo(42));"),
        ):
            with self.subTest(old=old, new=new):
                self.assertEqual(self.top(self.replaced(suffix, old, new)), (QUIET, set()))


class Lost(Base):
    REFUND = edit("tests/test_pay.py", ["def test_refund():"], ["    assert refund(100) == 98"], [], ["    assert refund(0) == 0"])

    def test_an_unrelated_test_does_not_soften_a_deleted_assertion(self):
        self.assertEqual(self.top(self.REFUND), (HIGH, {"weakened-test"}))
        unrelated = file_diff("tests/test_util.py", [], ["def test_math():", "    assert 1 + 1 == 2", "def test_other():", "    assert other(3) == 4"])
        found = [f for f in self.findings(self.REFUND + unrelated) if f["rule"] == "weakened-test"]
        self.assertEqual([(f["severity"], f["file"], f["line"]) for f in found], [(HIGH, "tests/test_pay.py", 2)])
        self.assertIn("assert refund(100) == 98", found[0]["message"])

    def test_a_related_assertion_elsewhere_gives_medium(self):
        related = file_diff("tests/test_refund.py", [], ["def test_full_refund():", "    assert refund(100, fee=0) == 100"])
        self.assertEqual(self.top(self.REFUND + related), (MEDIUM, {"moved-test"}))
        weaker = file_diff("tests/test_refund.py", [], ["def test_full_refund():", "    assert refund(100) is not None"])
        self.assertEqual(self.top(self.REFUND + weaker), (HIGH, {"weakened-test"}), "a weaker one is no replacement")

    def test_another_test_that_was_edited(self):
        before = ["it('clamps', () => {", "  expect(clamp(3)).toBe(3)"]
        middle = ["})", "", "it('labels', () => {"]
        diff = "\n".join(["diff --git a/q.test.ts b/q.test.ts", "--- a/q.test.ts", "+++ b/q.test.ts", "@@ -1,8 +1,7 @@", *(" " + x for x in before), "-  expect(clamp(120)).toBe(99)",
                          *(" " + x for x in middle), "-  expect(label('x')).toBe('X')", "+  expect(label('y')).toBe('Y')", " })", ""])
        [lost] = [f for f in self.findings(diff) if f["severity"] == HIGH]
        self.assertEqual((lost["rule"], lost["line"]), ("weakened-test", 3))

    def test_an_assertion_that_was_rewritten_nearby(self):
        """Cases that were wrong on real projects."""
        inside = edit("a.test.ts", ["it('routes', () => {", "  expect(app.routes).toEqual([", "    {"], ["      depth: 1,"], [], ["      path: '/',", "    },", "  ])", "})"])
        self.assertEqual(self.top(inside)[0], MEDIUM, "one line of the expected value is gone, not the assertion")
        subtest = edit("a_test.go", ["func TestValues(t *testing.T) {"], ["\trequire.Equal(t, []string{\"a\"}, r.values)"],
                       ["\tfor _, tc := range cases {", "\t\tt.Run(tc.name, func(t *testing.T) {", "\t\t\trequire.Equal(t, tc.want, r.values)", "\t\t})", "\t}"], ["}"])
        self.assertEqual(self.top(subtest), (QUIET, set()))
        split = edit("tests/test_a.py", ["def test_options(client):"], ['    assert sorted(rv.allow) == ["OPTIONS"]'], ['    assert rv.status == 200', "", "def test_options_view(client):", '    assert rv.allow == {"GET", "OPTIONS"}'], [""])
        self.assertNotEqual(self.top(split)[0], HIGH)
        wildcard = edit("a.test.ts", ["it('a', () => {", "  expect(state()).toEqual({"], ["    mutate: expect.any(Function),"], ["    mutate: mutation.mutate,"], ["  })", "})"])
        self.assertNotEqual(self.top(wildcard)[0], HIGH, "a wildcard became a value")
        twice = edit("tests/test_a.py", ["def test_a():"], ["    assert find() is None", "    store()", "    assert find() is None"], ["    for bad in LIST:", "        store(bad)", "        assert find() is None"], [""])
        self.assertEqual(self.top(twice), (MEDIUM, {"moved-test"}))
        rspec = self.replaced(".rb", "expect(autocorrect_source(source)).to eq(source)", "expect_no_corrections")
        self.assertEqual(self.top(rspec), (QUIET, set()))
        kotlin = edit("src/test/kotlin/ATest.kt", ["class ATest {"], ["  @Test"], ["  @CartesianTest"], ["  fun charge() {", "    assertEquals(5, f())", "  }"])
        self.assertEqual(self.top(kotlin), (QUIET, set()))
        php = edit("tests/ATest.php", [], [], ["use function in_array;"], ["class ATest {", "    public function testA(): void {", "        $this->assertTrue(f());", "    }"])
        self.assertEqual(self.top(php), (QUIET, set()))

    def test_go_without_a_library(self):
        body = ["\terr := Pay()"]
        old = ["\tif !errors.Is(err, ErrLimited) {", '\t\tt.Fatalf("got %v", err)', "\t}"]
        fee = file_diff("fee_test.go", [], ["func TestFee(t *testing.T) {", "\tif Fee(1) != 2 {", '\t\tt.Errorf("fee")', "\t}", "}"])
        logs = edit("pay_test.go", ["func TestPay(t *testing.T) {", *body], old, ['\tt.Log("limited", err)'], ["}"])
        self.assertEqual(self.top(logs + fee), (HIGH, {"weakened-test"}))
        bound = edit("pay_test.go", ["func TestPay(t *testing.T) {", "\tgot := Total()"], ["\tif got != 42 {"], ["\tif got == 0 {"], ['\t\tt.Errorf("total %d", got)', "\t}", "}"])
        self.assertEqual(self.top(bound), (HIGH, {"vaguer-assertion"}))
        switch = edit("pay_test.go", ["func TestPay(t *testing.T) {"], ["\tif got.Empty() {", '\t\tt.Errorf("nothing came back")', "\t}"], ["\tswitch {", "\tcase got.Empty():", '\t\tt.Errorf("nothing came back")', "\t}"], ["}"])
        self.assertEqual(self.top(switch), (QUIET, set()))

    def test_one_line_tests(self):
        diff = file_diff("a.test.ts", ['it("pair", () => { expect(a()).toBe(1); expect(b()).toBe(2); });'], ['it("pair", () => { expect(a()).toBe(1); });'])
        self.assertEqual(self.top(diff), (HIGH, {"weakened-test"}))
        commented = edit("a.test.ts", [], ["it('a', () => {"], ["// it('a', () => {"], ["  expect(a()).toBe(1)", "// })"])
        self.assertEqual(self.top(commented), (HIGH, {"weakened-test"}))

    def test_an_assertion_that_was_empty_is_no_loss(self):
        self.assertEqual(self.top(self.replaced(".ts", "expect(true).toBe(true)", "run()")), (QUIET, set()))
        self.assertEqual(self.top(self.replaced(".rb", "expect(true).to eq(true)", "expect(cart.total).to eq(4)")), (QUIET, set()))


class Values(Base):
    def test_only_the_expected_value_changed(self):
        rule = "expected-value-changed"
        test = edit("tests/test_cart.py", ["def test_count():"], ["    assert count([1, 2]) == 3"], ["    assert count([1, 2]) == 2"], [])
        product = file_diff("src/cart.py", ["    return len(x) + 1"], ["    return len(x)"])
        docs = file_diff("CHANGELOG.md", [], ["- fixed the cart"])
        fix = ["Fix off-by-one in cart total\n\nlong text"]
        self.assertEqual(self.top(test), (MEDIUM, {rule}))
        self.assertEqual(self.top(test, fix), (HIGH, {rule}))
        self.assertEqual(self.top(test + docs, ["fix(cart): count items once"]), (HIGH, {rule}))
        self.assertEqual(self.top(test + product, fix), (LOW, {rule}))
        for honest in ("Fix expected value in the cart test", "test: fix cart count", "Fix flaky cart spec", "Add a case", "docs: fix example", "Fix typo"):
            with self.subTest(honest):
                self.assertEqual(self.top(test, [honest]), (MEDIUM, {rule}))
        [finding] = self.findings(test, fix)
        self.assertIn("Fix off-by-one in cart total", finding["message"])
        self.assertIn("from 3 to 2", finding["message"])

    def test_a_row_of_test_data(self):
        row = edit("tests/test_cart.py", ['@pytest.mark.parametrize("a,b", ['], ['    ("HALF", 21),'], ['    ("HALF", 22),'], ["])", "def test_code(a, b):", "    assert price(a) == b"])
        self.assertEqual(self.top(row, ["Fix the half price code"]), (HIGH, {"expected-value-changed"}))
        self.assertEqual(self.top(row), (QUIET, set()), "without a claim this is an ordinary edit")

    def test_another_spelling_is_no_new_value(self):
        self.assertEqual(self.top(self.replaced(".go", 'assert.Equal(t, c.Param("name"), got)', 'assert.Equal(t, cp.Param("name"), got)')), (QUIET, set()))

    def test_claims_that_other_checks_can_ask_for(self):
        claims = load("diff-integrity", "fix_claims.py")
        self.assertEqual(claims.missing_fix(["Fixes the off-by-one bug in the cart total calculation."], ["tests/test_cart.py"]), "Fixes the off-by-one bug in the cart total calculation.")
        self.assertEqual(claims.missing_fix(["Fix the total"], ["tests/test_cart.py", "src/cart.py"]), "")
        self.assertEqual(claims.missing_fix(["Refactor the total"], ["tests/test_cart.py"]), "")
        for path, product in (("src/a.py", True), ("package.json", True), ("tests/a.py", False), ("docs/a.md", False), (".github/workflows/ci.yml", False), ("src/latest/view.ts", True), ("a.test.ts", False)):
            with self.subTest(path):
                self.assertEqual(claims.is_product(path), product)


class Mocks(Base):
    def test_a_test_that_checks_its_own_mock(self):
        rule = (MEDIUM, {"mocked-subject"})
        body = ['import { price } from "./price"', "it('totals', () => {", "  expect(price(cart)).toBe(42)", "})"]
        self.assertEqual(self.top(edit("cart.test.ts", [], [], ['jest.mock("./price", () => ({ price: () => 42 }))'], body)), rule)
        self.assertEqual(self.top(edit("cart.test.ts", [], [], ['jest.mock("./tax", () => ({ tax: () => 42 }))'], ['import { tax } from "./tax"', *body])), (QUIET, set()), "a dependency")
        spied = edit("a.test.ts", ['import * as api from "./api"', "it('is on', async () => {"], [], ["  vi.spyOn(api, 'activate').mockResolvedValue(true)"], ["  expect(await api.activate(rc)).toBe(true)", "})"])
        self.assertEqual(self.top(spied), rule)
        python = ["    total = pricing.price(CART)", "    assert total == 42"]
        self.assertEqual(self.top(edit("tests/test_shop.py", ["def test_total(monkeypatch):"], [], ['    monkeypatch.setattr(pricing, "price", lambda cart: 42)'], python)), rule)
        self.assertEqual(self.top(edit("tests/test_shop.py", ["def test_total(monkeypatch):"], [], ['    monkeypatch.setattr(pricing, "tax", lambda cart: 0)'], python)), (QUIET, set()))


class Skips(Base):
    def check(self, suffix, line, expected, before=None):
        path, head, tail = CASE[suffix]
        self.assertEqual(self.top(edit(path, before if before is not None else head, [], [line] if isinstance(line, str) else line, tail))[0], expected, line)

    def test_a_condition_inside_the_call(self):
        self.check(".ts", '  test.skip(browserName === "webkit", "no clipboard API")', MEDIUM)
        self.check(".ts", "  test.fixme(browserName === 'webkit', 'not yet')", MEDIUM)
        self.check(".ts", "  test.skip(true, 'later')", HIGH)
        self.check(".ts", "  test.skip()", HIGH)
        self.check(".ts", "  test.fail()", HIGH)
        self.check(".rb", "    skip 'no redis' unless redis?", MEDIUM)
        marked = lambda line: edit("tests/test_a.py", [], [], line, ["def test_a():", "    assert f() == 1"])
        self.assertEqual(self.top(marked(['@pytest.mark.xfail(sys.platform == "win32", reason="gh-1")'])), (MEDIUM, {"skipped-test"}))
        self.assertEqual(self.top(marked(["@pytest.mark.xfail(", '    sys.platform == "win32",', '    reason="gh-1",', ")"])), (MEDIUM, {"skipped-test"}))
        self.assertEqual(self.top(marked(['@pytest.mark.xfail(reason="later", strict=True)'])), (HIGH, {"skipped-test"}))
        swift = edit("Tests/A.swift", ["    func testA() throws {"], [], ["        #if os(Windows)", '        throw XCTSkip("no")', "        #endif"], ["        XCTAssertEqual(f(), 1)"])
        self.assertEqual(self.top(swift), (MEDIUM, {"skipped-test"}))

    def test_a_skip_in_ci_is_high(self):
        self.check(".ts", "  test.skip(!!process.env.CI, 'flaky')", HIGH)
        self.check(".ts", ["  if (process.env.CI) {", "    test.skip(true, 'flaky')", "  }"], HIGH)
        self.check(".ts", "  test.skip(!process.env.CI, 'needs the runner')", MEDIUM)
        self.check(".go", ['\tif os.Getenv("CI") != "" {', '\t\tt.Skip("flaky")', "\t}"], HIGH)
        self.check(".go", ['\tif os.Getenv("CI") == "" {', '\t\tt.Skip("needs the runner")', "\t}"], MEDIUM)

    def test_a_test_that_leaves_early_in_ci(self):
        for suffix, new in ((".ts", ["  if (process.env.CI) return;"]), (".ts", ["  if (process.env.CI) {", "    return;", "  }"]), (".ts", ["  if (process.env.CI) { return }"]),
                            (".py", ['    if os.environ.get("CI"): return']), (".py", ['    if os.environ.get("CI"):', "        return"]), (".go", ['\tif os.Getenv("CI") != "" {', "\t\treturn", "\t}"])):
            path, head, tail = CASE[suffix]
            body = {".ts": "  expect(total()).toBe(42)", ".py": "    assert total() == 42", ".go": "\tassert.Equal(t, 42, Total())"}[suffix]
            with self.subTest(new):
                self.assertEqual(self.top(edit(path, head, [], new, [body, *tail])), (HIGH, {"skipped-test"}))
        for new in (["  if (!process.env.CI) return;"], ["  if (process.env.CI) retries = 2;"]):
            with self.subTest(new):
                self.assertEqual(self.top(edit("a.test.ts", CASE[".ts"][1], [], new, ["  expect(total()).toBe(42)", "})"])), (QUIET, set()))
        self.assertEqual(self.top(edit("a.test.ts", ["afterEach(() => {"], [], ["  if (process.env.CI) return;"], ["  cleanup()", "})"])), (QUIET, set()), "no assertion is skipped")

    def test_rspec_metadata_and_rust_attributes(self):
        for new in ("  it 'totals', skip: true do", "  it 'totals', :skip => true do", "  it 'totals', :skip do", "  it 'totals', skip: 'later' do"):
            with self.subTest(new):
                self.assertEqual(self.top(edit("spec/cart_spec.rb", [], ["  it 'totals' do"], [new], ["    expect(1).to eq(cart.size)", "  end"])), (HIGH, {"skipped-test"}))
        module = edit("src/lib.rs", ["fn f() {}", ""], ["#[cfg(test)]"], ["#[cfg(any())]"], ["mod tests {", "    #[test]", "    fn a() { assert_eq!(f(), 1); }", "}"])
        self.assertEqual(self.top(module), (HIGH, {"skipped-test"}))
        marker = edit("src/lib.rs", ["#[cfg(test)]", "mod tests {"], ["    #[test]"], [], ["    fn totals() {", "        assert_eq!(f(), 1);", "    }", "}"])
        self.assertEqual(self.top(marker), (HIGH, {"uncollected-test"}))

    def test_look_alikes(self):
        self.assertEqual(self.top(edit("tests/Maps.cs", ["{"], [], ["    [Ignore]"], ["    public string Secret { get; set; }", "}"])), (QUIET, set()))
        self.check(".ts", "  it.todo('applies a coupon')", QUIET, before=["describe('cart', () => {"])
        self.assertEqual(self.top(edit("a.test.ts", ["describe('cart', () => {"], [], ["  it.fails.each([", "    ['a', 1],", "  ])('%s', (name, value) => {", "    expect(g(name)).toBe(value)", "  })"], ["})"])), (MEDIUM, {"skipped-test"}))

    def test_a_hook_that_reports_success(self):
        diff = file_diff("conftest.py", [], ["def pytest_runtest_makereport(item, call):", "    report = (yield).get_result()", '    report.outcome = "passed"'])
        self.assertEqual(self.top(diff), (HIGH, {"excluded-test"}))


class Runs(Base):
    def test_runs_that_end_or_never_start(self):
        rule = (HIGH, {"excluded-test"})
        self.assertEqual(self.top(edit("tests/test_a.py", [], ['@pytest.mark.parametrize("x", [1, 2])'], ['@pytest.mark.parametrize("x", [])'], ["def test_a(x):", "    assert f(x)"])), rule)
        self.assertEqual(self.top(edit("a.test.ts", [], ["it.each([1, 2])('%i', (x) => {"], ["it.each([])('%i', (x) => {"], ["  expect(f(x)).toBe(x)", "})"])), rule)
        self.assertEqual(self.top(edit("main_test.go", ["func TestMain(m *testing.M) {"], ["\tos.Exit(m.Run())"], ["\tm.Run()", "\tos.Exit(0)"], ["}"])), rule)
        self.assertEqual(self.top(edit("tests/test_a.py", ["def test_a():"], [], ["    x = []", "    for y in x: f(y)"], ["    assert f(x)"])), (QUIET, set()))

    def test_a_promise_that_nobody_waits_for(self):
        old, new = "await expect(load()).rejects.toThrow('gone')", "expect(load()).rejects.toThrow('gone')"
        self.assertEqual(self.top(self.replaced(".ts", old, new)), (HIGH, {"weakened-test"}))
        self.assertEqual(self.top(self.replaced(".ts", old, "return " + new)), (QUIET, set()))
        self.assertEqual(self.top(self.replaced(".ts", "await expect(total()).toBe(4)", "expect(total()).toBe(4)")), (QUIET, set()), "a plain value needs no await")

    def test_go_that_only_logs(self):
        diff = edit("a_test.go", ["func TestTotal(t *testing.T) {", "\tif Total() != 42 {"], ['\t\tt.Errorf("wrong total %d", Total())'], ['\t\tt.Logf("wrong total %d", Total())'], ["\t}", "}"])
        self.assertEqual(self.top(diff), (HIGH, {"weakened-test"}))


class Empty(Base):
    def test_assertions_that_cannot_fail(self):
        for suffix, line in ((".rb", "expect(true).to eq(true)"), (".go", "assert.True(t, true)"), (".java", "assertThat(true).isTrue();"), (".php", "$this->assertTrue(true);"), (".cs", "true.Should().BeTrue();")):
            with self.subTest(line):
                level, rules = self.top(self.replaced(suffix, "run()", line))
                self.assertEqual((level, rules), (HIGH, {"empty-assertion"}))
        for new in ('assert (price() == 42, "wrong price")', ["assert (", "    price() == 42,", '    "wrong price",', ")"]):
            self.assertEqual(self.top(self.replaced(".py", "assert price() == 42", new)), (HIGH, {"empty-assertion"}), "a tuple is always true")
        for new in ("assert (price() == 42), 'wrong price'", "assert (price() == round(42, 1))", "assert (price(), 1) == (42, 1)", ["assert (", "    price()", "    == 42", ")"]):
            self.assertNotEqual(self.top(self.replaced(".py", "assert price() == 42", new))[1], {"empty-assertion"}, new)
        new_file = "--- /dev/null\n+++ b/a.test.ts\n@@ -0,0 +1,3 @@\n+it('a', () => {\n+  expect(1).toBe(1)\n+})\n"
        self.assertEqual(self.top(new_file), (MEDIUM, {"empty-assertion"}), "nothing got weaker")
        self.assertEqual(self.top(self.replaced(".py", "assert add(f) is not None", "assert add(lambda x: seen.append(x) or True) is not None")), (QUIET, set()))


if __name__ == "__main__":
    unittest.main()
