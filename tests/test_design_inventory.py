"""Tests for the inventory script of frontend-design (plugins/apei-web). No network, standard library only."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_a11y_check import load
from test_scripts import TempCase, call_main, write

tool = load("frontend-design", "design_inventory.py")

THEME = """:root { --background: #ffffff; --primary: #2563eb; --radius: 8px; }
.dark { --background: #0b0b0b; }
"""
CARD = '<div className="rounded-md bg-primary p-4 text-sm text-muted-foreground"><p className="p-2 text-sm">x</p></div>\n'


class Inventory(TempCase):
    def run_tool(self, *args):
        return call_main(tool, str(self.root), *args)

    def values(self, kind, text, name="a.tsx"):
        return [u.value for u in tool.read_uses(text, name) if u.kind == kind]

    def test_overview_shows_tokens_steps_and_components(self):
        write(self.root, {"src/app.css": THEME})
        write(self.root, {"src/components/ui/button.tsx": CARD})
        write(self.root, {"src/Größe.tsx": '<b className="text-sm" style={{ color: "#c0ffee" }}>x</b>'})
        code, out = self.run_tool()
        self.assertEqual(code, 0, out)
        for part in ("--background: #ffffff  dark: #0b0b0b", "--primary: #2563eb", "text-sm 3", "Spacing steps: 4 1, 2 1", "rounded-md 1", "Shared components (1): button", "#c0ffee 1", "3 files read"):
            self.assertIn(part, out)
        self.assertNotIn("--radius", out)
        code, out = self.run_tool("--format", "json")
        self.assertEqual(json.loads(out)["files"], 3)

    def test_tokens_that_live_elsewhere(self):
        write(self.root, {"a.css": "a { color: var(--jf-main); }"})
        self.assertIn("defined outside the stylesheets", self.run_tool()[1])
        write(self.root, {"a.css": "a { color: #123456; }"})
        self.assertIn("Color tokens: none in this folder", self.run_tool()[1])

    def test_words_that_are_no_design_value(self):
        self.assertEqual(self.values("size", 'const id = "text-uuid"; let x = "text-center"'), [])
        self.assertEqual(self.values("space", '<i className="p-[env(safe-area-inset-bottom)] m-auto p-0 -mt-2" />'), ["2"])
        self.assertEqual(self.values("size", "a { font-size: inherit } b { font-size: var(--s) } c { font-size: 14px !important }", "a.css"), ["14px"])
        self.assertEqual(self.values("corner", "a { border-radius: $r } b { border-radius: 4px }", "a.scss"), ["4px"])
        write(self.root, {"a.tsx": '<i id="text-to-speech" className="border-box text-primary" />'})
        self.assertIn("Colors used by name: primary 1\n", self.run_tool()[1])

    def test_nothing_to_read(self):
        write(self.root, {"readme.md": "x"})
        self.assertEqual(self.run_tool()[0], 2)
        self.assertEqual(call_main(tool, str(self.root / "gone"))[0], 2)


class Branch(TempCase):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        write(self.root, {"src/app.css": THEME})
        for number in range(10):
            write(self.root, {f"src/C{number}.tsx": CARD})
        self.git("add", "-A")
        self.git("commit", "-qm", "a")

    def found(self, text, *args):
        write(self.root, {"src/New.tsx": text})
        code, out = call_main(tool, str(self.root), "--base", "HEAD", "--format", "json", *args)
        return code, [(f["severity"], f["rule"]) for f in json.loads(out)["findings"]]

    def test_raw_colors(self):
        self.assertEqual(self.found('<b className="bg-[#2563EB]">x</b>'), (0, [("MEDIUM", "raw-color")]))
        self.assertEqual(self.found('<b style={{ color: "rgb(37 99 235)" }}>x</b>', "--strict"), (1, [("MEDIUM", "raw-color")]))
        self.assertEqual(self.found('<b className="bg-[#2563ec]">x</b>')[1], [("LOW", "raw-color")])

    def test_theme_of_another_app_in_the_repository(self):
        write(self.root, {"docs/theme.css": ":root { --md-accent: #b51f08; }", "src/a.css": "a { color: #b51f08; }"})
        self.assertEqual([r for _, r in self.found(CARD)[1]], ["raw-color"])  # a new color for src, but not "the value of --md-accent"
        self.assertEqual(self.found(CARD)[1][0][0], "LOW")
        write(self.root, {"src/a.css": "a { color: #b51f08; } b { color: var(--md-accent); }"})
        self.assertEqual(self.found(CARD)[1], [("MEDIUM", "raw-color")])

    def test_new_steps(self):
        self.assertEqual(sorted(self.found('<b className="p-[13px] text-[15px] rounded-3xl">x</b>')[1]), [("LOW", "new-corner"), ("LOW", "new-size"), ("LOW", "new-space")])

    def test_new_font(self):
        def fonts(before, after):
            write(self.root, {"src/type.css": before})
            self.git("add", "-A")
            self.git("commit", "-qm", "fonts")
            write(self.root, {"src/type.css": before + after})
            return [f["message"].split(" is ")[0] for f in json.loads(call_main(tool, str(self.root), "--base", "HEAD", "--format", "json")[1])["findings"] if f["rule"] == "new-font"]
        self.assertEqual(fonts("body { font-family: Inter, sans-serif }\n", "h1 { font-family: Papyrus, serif }\n"), ["Papyrus"])
        self.assertEqual(fonts(":root { --font-sans: 'Inter', sans-serif }\n", "h1 { font-family: Papyrus }\nh2 { font-family: Inter }\ncode { font-family: monospace }\n"), ["Papyrus"])
        self.assertEqual(fonts("a { color: red }\n", "h1 { font-family: Inter }\n"), [])  # the first font is no second one

    def test_what_the_project_already_uses_is_quiet(self):
        self.assertEqual(self.found(CARD)[1], [])
        self.assertEqual(self.found('<svg><path fill="#2563eb" /></svg>')[1], [])
        self.assertEqual(self.found('<b className="bg-[#2563eb]">{/* apei-allow: mail client, no variables */}x</b>')[1], [])

    def test_unknown_base(self):
        write(self.root, {"src/New.tsx": CARD})
        self.assertEqual(call_main(tool, str(self.root), "--base", "nope")[0], 2)

    def test_change_without_a_front_end(self):
        write(self.root, {"NOTES.md": "x"})
        self.assertEqual(call_main(tool, str(self.root), "--base", "HEAD")[0], 0)


if __name__ == "__main__":
    unittest.main()
