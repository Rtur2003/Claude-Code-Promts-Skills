"""Tests for theme-contrast (plugins/apei-web). No network, standard library only."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_a11y_check import load
from test_scripts import TempCase, call_main, write

tool = load("theme-contrast", "check_contrast.py")
colors = tool.colors


class ColorMath(unittest.TestCase):
    def percent(self, text, dark=False):
        return [100 * v for v in colors.parse(text, dark)]

    def test_samples_of_css_color_4(self):
        """Pairs that the specification prints next to each other (css-color-4, sections on Lab, Oklab, and hwb)."""
        samples = {
            "lab(29.2345% 39.3825 20.0664)": (49.06, 13.87, 15.9), "lab(52.2345 40.1645 59.9971)": (77.61, 36.34, 2.45),
            "lab(67.5345 -8.6911 -41.6019)": (38.29, 67.27, 93.85), "lab(51.2345% -13.6271 16.2401)": (41.587, 50.367, 36.664), "lab(50% 0 0)": (46.6327,) * 3,
            "oklab(40.101% 0.1147 0.0453)": (49.06, 13.87, 15.9), "oklab(66.016% -0.1084 0.1114)": (40.73, 65.12, 22.35), "oklab(42.1% 41% -25%)": (50.2, 0, 50.2),
            "oklch(40.101% 0.12332 21.555)": (49.06, 13.87, 15.9), "oklch(72.322% 0.12403 247.996)": (38.29, 67.27, 93.85), "oklch(42.1% 48.25% 328.4)": (50.2, 0, 50.2),
            "oklch(50% 0 none)": (38.8573,) * 3, "hwb(150 20% 10%)": (20, 90, 55), "hwb(45 40% 80%)": (33.33,) * 3,
        }
        for text, expected in samples.items():
            for got, want in zip(self.percent(text), expected):
                self.assertAlmostEqual(got, want, delta=0.7 if "42.1%" in text else 0.1, msg=text)

    def test_syntax(self):
        for text, expected in {"#fff": "#ffffff", "#0f08": "#00ff00", "rebeccapurple": "#663399", "rgb(255 0 0 / 50%)": "#ff0000", "rgba(0, 128, 255, .5)": "#0080ff",
                               "hsl(120deg 100% 25%)": "#008000", "hsl(210, 40%, 96.1%)": "#f1f5f9", "color(srgb 1 0.5 0)": "#ff8000", "light-dark(#111, #eee)": "#111111",
                               "color-mix(in srgb, red, blue 25%)": "#bf0040", "color-mix(in oklab, white, black)": "#636363"}.items():
            self.assertEqual(colors.hexadecimal(colors.parse(text)), expected, text)
        self.assertEqual(colors.hexadecimal(colors.parse("light-dark(#111, #eee)", dark=True)), "#eeeeee")
        # css-color-5: premultiplied, and 20% with 60% leaves a multiplier of 0.8
        mixed = colors.parse("color-mix(in srgb, rgb(100% 0% 0% / 0.7) 20%, rgb(0% 100% 0% / 0.2) 60%)")
        for got, want in zip(mixed, (0.53846, 0.46154, 0, 0.26)):
            self.assertAlmostEqual(got, want, places=4)
        for text in ("currentColor", "rgb(from red r g b)", "oklch(calc(1 - 0.5) 0 0)", "color-mix(in lch, red, blue)", "color(rec2020 1 0 0)"):
            with self.assertRaises(colors.Unknown, msg=text):
                colors.parse(text)
        for text in ("1rem", "0 1px 2px", "Inter, sans-serif", "url(x.png)"):
            self.assertIsNone(colors.parse(text), text)

    def test_ratios_published_by_w3c(self):
        """Understanding 1.4.11 prints these ratios, some rounded."""
        for one, two, ratio in (("#aaa", "#fff", 2.32), ("#888", "#fff", 3.5), ("#949494", "#fff", 3.0), ("#fff000", "#fff", 1.2), ("#e5e5e5", "#6221ea", 5.6), ("#000", "#fff", 21)):
            self.assertAlmostEqual(colors.contrast(colors.parse(one), colors.parse(two)), ratio, delta=0.1, msg=one)
        self.assertEqual(tool.cut(4.499), "4.49")

    def test_suggestion_passes(self):
        for color in ("#999999", "#ff6467", "#f97316"):
            for back in ("#ffffff", "#0a0a0a", "#1b1b1f"):
                found, _ = colors.nearest(colors.parse(color), colors.parse(back), 4.5)
                self.assertGreaterEqual(colors.contrast(colors.parse(found), colors.parse(back)), 4.5)


class Themes(TempCase):
    def run_on(self, css, *args, name="theme.css"):
        write(self.root, {name: css})
        code, output = call_main(tool, self.root / name, "--format", "json", *args)
        report = json.loads(output)
        return code, [(f["severity"], f["rule"], f["message"].split(" is ")[0]) for f in report["findings"]], report

    def test_shadcn_light_and_dark(self):
        css = """
@import "tailwindcss";
@custom-variant dark (&:is(.dark *));
:root { --radius: 0.5rem; --background: oklch(1 0 0); --foreground: oklch(0.145 0 0); --muted: oklch(0.97 0 0); --muted-foreground: oklch(0.556 0 0); }
.dark { --background: oklch(0.145 0 0); --foreground: oklch(0.985 0 0); --muted: oklch(0.269 0 0); --muted-foreground: oklch(0.45 0 0); }
@theme inline { --color-background: var(--background); --color-foreground: var(--foreground); --color-muted: var(--muted); --color-muted-foreground: var(--muted-foreground); }
"""
        code, findings, report = self.run_on(css)
        self.assertEqual(code, 1)
        messages = [f["message"] for f in report["findings"]]
        self.assertEqual(sum("in the light" in m for m in messages), 0)
        self.assertTrue(any(m.startswith("--muted-foreground on --muted is 4.33:1 in the default theme") for m in messages), messages)
        self.assertTrue(any("--muted-foreground on --muted is 2.0" in m and "dark theme" in m for m in messages), messages)
        self.assertFalse(any("--foreground on --background" in m for m in messages))

    def test_scopes(self):
        base = ":root { --bg: #fff; --text: #222; }\n"
        for dark in ("@media (prefers-color-scheme: dark) { :root:not([data-theme=light]) { --text: #333; --bg: #000 } }", "[data-theme='dark'] { --bg: #000; --text: #333 }",
                     "html.theme--dark { --bg: #000; --text: #333 }", ":root { @variant dark { --bg: #000; --text: #333; } }"):
            code, findings, report = self.run_on(base + dark)
            self.assertEqual(len(findings), 1, dark)
            self.assertIn("in the dark theme", report["findings"][0]["message"])
        code, findings, report = self.run_on(base + ".theme-rose { --text: #fbb }\n@media print { :root { --text: #eee } }")
        self.assertEqual([("rose" in f["message"]) for f in report["findings"]], [True])
        code, findings, _ = self.run_on('@plugin "daisyui/theme" { name: "acid"; --color-primary: #ffff00; --color-primary-content: #ffffff; --color-base-100: #fff; }')
        self.assertEqual(findings, [("HIGH", "contrast", "--color-primary-content on --color-primary")])

    def test_naming_habits(self):
        for css, pair in {
            "--md-sys-color-primary: #ccc; --md-sys-color-on-primary: #fff": "--md-sys-color-on-primary on --md-sys-color-primary",
            "--btn-bg: #ccc; --btn-text: #fff": "--btn-text on --btn-bg", "--bs-btn-bg: #ccc; --bs-btn-color: #fff": "--bs-btn-color on --bs-btn-bg",
            "--accent-9: #ccc; --accent-contrast: #fff": "--accent-contrast on --accent-9", "--vp-c-bg: #fff; --vp-c-text-3: #ccc": "--vp-c-text-3 on --vp-c-bg",
            "--background: 0 0% 100%; --destructive: 0 100% 80%": "--destructive on --background",
        }.items():
            self.assertEqual(self.run_on(f":root {{ {css} }}")[1], [("HIGH", "contrast", pair)], css)
        self.assertEqual(self.run_on(":root { --background: #fff; --ring: #ccc }")[1], [("MEDIUM", "contrast", "--ring on --background")])

    def test_quiet_look_alikes(self):
        css = (":root { --bg: #fff; --text: #222; --text-sm: 0.875rem; --text-disabled: #ccc; --border: #eee; --input: #eee; --shadow-color: #ddd; --primary-bg: #06c; --primary-fg: #004a99;"
               " --primary-contrast: #fff }\n.btn:disabled { color: #ccc; background: #ddd }\nprogress { color: #fc0; background: #eee }\n.x::selection { color: #fff; background: #eee }\n.logo-hidden { color: #fff; background: #fff }")
        code, findings, report = self.run_on(css)
        self.assertEqual((code, findings), (0, []), report)

    def test_rule_with_both_colors(self):
        code, findings, _ = self.run_on(":root { --brand: #ccc }\n.badge {\n  background: var(--brand) no-repeat;\n  color: white;\n}")
        self.assertEqual((code, [f[:2] for f in findings]), (1, [("HIGH", "contrast-rule")]))
        # The same rule is not judged when a parent sets the variable again.
        css = ":root { --back: #eee; --ink: #fff; --background: #fff; --foreground: #000 }\n.bar { --back: #036 }\n.bar .link { color: var(--ink); background: var(--back) }"
        self.assertEqual(self.run_on(css)[:2], (0, []))

    def test_unknown_values_are_not_a_pass(self):
        code, findings, report = self.run_on(":root { --background: #fff; --foreground: var(--from-script) }")
        self.assertEqual((code, findings), (2, []))
        self.assertIn("--from-script is not defined", report["not_checked"][0]["reason"])
        self.assertEqual(self.run_on(":root { --card: rgb(0 0 0 / 10%); --card-foreground: #000 }")[0], 2)
        self.assertEqual(self.run_on(":root { --background: #000; --card: rgb(255 255 255 / 10%); --card-foreground: #fff }")[0], 0)
        self.assertEqual(self.run_on("p { margin: 0 }")[0], 2)
        self.assertEqual(call_main(tool, self.root / "missing.css")[0], 2)

    def test_pair_option_and_list(self):
        css = ":root { --ink: #777; --paper: #fff }"
        code, _, report = self.run_on(css, "--pair", "ink", "paper")
        self.assertEqual(code, 1)
        self.assertIn("4.47:1", report["findings"][0]["message"])
        self.assertEqual(self.run_on(css, "--pair", "ink", "paper", "3", "--list")[0], 0)
        self.assertEqual(self.run_on(css, "--pair", "ink", "nothing")[0], 2)

    def test_pair_of_plain_colors(self):
        def ask(*args):
            code, output = call_main(tool, *args, "--format", "json")
            report = json.loads(output)
            return code, " ".join(f["message"] for f in report["findings"]) + " ".join(report["notes"])
        self.assertEqual(ask("--pair", "#767676", "white"), (0, "#767676 on white is 4.54:1, which passes 4.5:1."))
        code, message = ask("--pair", "#777", "#fff")
        self.assertEqual(code, 1)
        self.assertIn("#777 on #fff is 4.47:1. It needs 4.5:1 (WCAG 1.4.3). Passes with text #767676", message)
        self.assertIn("text oklch(", ask("--pair", "oklch(0.7 0.1 200)", "hsl(0 0% 100%)")[1])
        self.assertNotIn("Passes with", ask("--pair", "rgba(0,0,0,.5)", "white")[1])  # it would change with the background
        self.assertEqual(ask("--pair", "#949494", "#fff", "3")[0], 0)
        self.assertEqual(ask("--pair", "#fff", "#0008")[0], 2)
        self.assertEqual(ask("--pair", "nocolor", "#fff")[0], 2)
        css = ":root { --paper: #fff; --red: #000 }"
        self.assertIn("#ccc on --paper is 1.60:1", self.run_on(css, "--pair", "#ccc", "paper")[2]["findings"][0]["message"])
        self.assertEqual(self.run_on(css, "--pair", "red", "paper")[0], 0)  # a token wins over the color name

    def test_smallest_change_in_the_notation_of_the_file(self):
        for css, start in ((":root { --primary: oklch(0.7 0.1 200); --primary-foreground: oklch(1 0 0) }", "--primary: oklch("), (":root { --primary: 200 50% 60%; --primary-foreground: 0 0% 100% }", "--primary: 19"),
                           (":root { --primary: #60b0c0; --primary-foreground: #fff }", "--primary: #")):
            message = self.run_on(css)[2]["findings"][0]["message"]
            self.assertIn("Smallest change that passes: " + start, message)
            value = message.split("passes: --primary: ")[1].split(" (or")[0].rstrip(".")
            code, findings, _ = self.run_on(css.replace(css.split("--primary: ")[1].split(";")[0], value))
            self.assertEqual((code, findings), (0, []), value)
        # white text on a brand color: the brand color moves, not the text to black; and nobody changes the page for a ring
        self.assertNotIn("--background:", self.run_on(":root { --background: #fff; --ring: #ccc }")[2]["findings"][0]["message"])

    def test_tailwind_4_theme(self):
        self.assertEqual(self.run_on("@theme { --color-brand: #ccc; --color-brand-foreground: #fff; --text-base: 1rem; --text-base--line-height: 1.5 }")[1], [("HIGH", "contrast", "--color-brand-foreground on --color-brand")])
        self.assertEqual(self.run_on("@theme static { --color-card: #111; --color-card-foreground: #fff }")[:2], (0, []))
        self.assertEqual(self.run_on("@layer base { :root { --sidebar: 0 0% 98%; --sidebar-foreground: 240 5% 70% } }")[1], [("HIGH", "contrast", "--sidebar-foreground on --sidebar")])

    def classes(self, files):
        write(self.root, files)
        code, output = call_main(tool, self.root, "--format", "json")
        return [(f["severity"], f["rule"], f["message"].split(". ")[0]) for f in json.loads(output)["findings"]]

    def test_tailwind_classes(self):
        self.assertEqual(self.classes({"a.tsx": "const a = <p className='bg-gray-100 p-2 text-gray-400'>x</p>;\nconst b = cn('bg-gray-100 text-gray-400', c);\n"}),
                         [("HIGH", "contrast-class", "text-gray-400 on bg-gray-100 is 2.36:1")])
        self.assertEqual(self.classes({"a.tsx": "const a = <section className='bg-gray-900'><div><p className='text-gray-600'>x</p></div></section>;"}),
                         [("HIGH", "contrast-class", "text-gray-600 inside an element with bg-gray-900 is 2.34:1")])
        self.assertEqual(self.classes({"a.tsx": "const a = <p className='bg-white text-black dark:bg-gray-800 dark:text-gray-600'>x</p>;"}),
                         [("HIGH", "contrast-class", "text-gray-600 on bg-gray-800 is 1.94:1 (dark)")])
        self.assertEqual(self.classes({"a.tsx": "const a = <h1 className='bg-white text-[#949494] text-3xl hover:text-[#ccc]'>x</h1>;"}), [("HIGH", "contrast-class", "text-[#ccc] on bg-white is 1.60:1 (hover)")])
        self.assertIn("Passes with text-gray-600", json.loads(call_main(tool, write(self.root, {"b/a.html": "<p class='bg-gray-100 text-gray-400'>x</p>"}) or self.root / "b", "--format", "json")[1])["findings"][0]["message"])

    def test_tailwind_classes_that_say_nothing(self):
        quiet = ["bg-gray-100 text-sm text-center", "bg-gradient-to-r bg-white text-gray-200", "bg-white md:text-gray-200 text-black", "bg-gray-100 text-gray-400 cursor-not-allowed", "bg-white placeholder:text-gray-300 text-black",
                 "bg-red-500/10 text-red-300", "bg-brand text-white", "bg-white text-2xl text-[#949494]", "bg-white text-current", "group-hover:bg-white text-white"]
        for number, classes in enumerate(quiet):
            self.assertEqual(self.classes({"a.tsx": f"const a = <p className='{classes}'>x</p>;"}), [], classes)
        for source in ("<section className='bg-gray-900'><Card><p className='text-gray-600'>x</p></Card></section>", "<section className='bg-gray-900'><p className={c}><span className='text-gray-600'>x</span></p></section>",
                       "<section className='bg-gray-900'><span className='text-gray-600'>|</span></section>", "<section className='bg-gray-900'><Star className='text-gray-600' /></section>"):
            self.assertEqual(self.classes({"a.tsx": f"const a = {source};"}), [], source)

    def test_opacity_classes_of_tailwind_3(self):
        page = {"theme.css": ":root { --background: #111827; --foreground: #fff }"}
        self.assertEqual(self.classes({"a.tsx": "const a = <p className='bg-blue-600 bg-opacity-20 text-blue-200'>x</p>;"}), [])  # what lies below is not known
        self.assertEqual(self.classes({**page, "a.tsx": "const a = <p className='bg-yellow-300 bg-opacity-10 text-white'>x</p>;"}), [])
        self.assertEqual(self.classes({**page, "a.tsx": "const a = <p className='bg-yellow-300 bg-opacity-[0.07] text-white'>x</p>;"}), [])
        for shown in ("bg-yellow-300 bg-opacity-100 text-white", "bg-yellow-300 text-white hover:bg-opacity-10"):
            self.assertEqual(self.classes({**page, "a.tsx": f"const a = <p className='{shown}'>x</p>;"}), [("HIGH", "contrast-class", "text-white on bg-yellow-300 is 1.32:1")], shown)
        self.assertEqual([f[0] for f in self.classes({**page, "a.tsx": "const a = <p className='bg-yellow-300 bg-opacity-90 text-white'>x</p>;"})], ["MEDIUM"])

    def test_two_applications_in_one_repository(self):
        web = {"apps/web/theme.css": ":root { --accent: #f1f5f9; --background: #fff }", "apps/mobile/tailwind.config.js": "module.exports = { theme: { colors: { accent: '#6d28d9' } } }"}
        button = "const a = <p className='bg-accent text-white'>x</p>;"
        self.assertEqual(self.classes({**web, "apps/mobile/a.tsx": button}), [])
        self.assertEqual(self.classes({**web, "apps/web/a.tsx": button})[0][0], "HIGH")
        self.assertEqual(self.classes({"packages/ui/theme.css": web["apps/web/theme.css"], "apps/shop/a.tsx": button})[0][0], "HIGH")

    def test_classes_mean_what_the_project_says(self):
        page = {"a.tsx": "const a = <p className='bg-gray-100 text-gray-400'>x</p>;"}
        self.assertEqual(self.classes({**page, "theme.css": "@theme { --color-gray-400: #222 }"}), [])
        self.assertEqual(self.classes({**page, "theme.css": "@theme { --color-*: initial; --color-ink: #222 }"}), [])
        self.assertEqual(self.classes({**page, "theme.css": "", "tailwind.config.js": "module.exports = { theme: { colors: { gray: { 100: '#fff', 400: '#000' } } } }"}), [])

    def test_folder_names_in_other_files_and_unused_tokens(self):
        write(self.root, {"my app é/tokens.css": ":root { --gray: #ccc }", "my app é/theme.css": ":root { --background: #fff; --card: #fff; --foreground: var(--gray); --card-foreground: #ccc }",
                          "my app é/a.tsx": "const a = <p className='text-foreground' />"})
        code, output = call_main(tool, self.root / "my app é", "--format", "json")
        found = {f["message"].split(" is ")[0]: f["severity"] for f in json.loads(output)["findings"]}
        self.assertEqual((code, found), (1, {"--foreground on --background": "HIGH", "--card-foreground on --card": "LOW"}))

    def test_base(self):
        write(self.root, {"t.css": ":root {\n  --background: #fff;\n  --foreground: #ccc;\n  --card: #fff;\n  --card-foreground: #222;\n}\n"})
        self.git("init", "-q", "-b", "trunk")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")
        self.assertEqual(call_main(tool, self.root, "--base", "trunk")[0], 0)
        write(self.root, {"t.css": ":root {\n  --background: #fff;\n  --foreground: #ccc;\n  --card: #fff;\n  --card-foreground: #ddd;\n}\n"})
        code, output = call_main(tool, self.root, "--base", "trunk")
        self.assertEqual(code, 1, output)
        self.assertIn("--card-foreground", output)
        self.assertNotIn("--foreground on", output)


if __name__ == "__main__":
    unittest.main()
