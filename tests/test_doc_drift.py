"""Tests for plugins/apei-research/skills/doc-drift. No network."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_quote_check import load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("doc-drift", "check_doc_drift")
PACKAGE = json.dumps({"name": "shop", "version": "2.3.0", "scripts": {"dev": "vite", "test:unit": "vitest"}, "engines": {"node": ">=20"}, "main": "dist/index.js", "bin": {"shopctl": "cli.js"}})


class Base(TempCase):
    def check(self, files, *args):
        write(self.root, files)
        return call_main(tool, self.root, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))


class Commands(Base):
    FILES = {"package.json": PACKAGE, "Makefile": "build: src\n\tgo build\n.PHONY: lint\nlint:\n\t@true\nbin/%: x\n", "scripts/deploy.sh": "", "tools/seed.py": "", "compose.yaml": "services:\n  db:\n    image: postgres\n  api:\n    build: .\n", "justfile": "check: \n  echo\n"}

    def test_right_commands_are_quiet(self):
        page = """# Shop

```bash
$ npm run dev && npm run test:unit -- --watch
$ make -C . build VERSION=1 && make bin/tool lint
$ ./scripts/deploy.sh prod   # the script
$ python tools/seed.py
$ docker compose up -d api db
$ docker compose exec db psql -U me nothing
$ just check
```

Run `npm install`, `npm run <name>`, `pnpm add zod`, or `yarn dlx x`. See the other repo's `npm run link`.

```bash
npm create vite@latest demo
npm run storybook
```
"""
        code, output = self.check({**self.FILES, "README.md": page})
        self.assertEqual((code, self.rules(output)), (0, []), output)

    def test_dead_commands(self):
        for command, severity, rule in (("npm run deploy:prod", "HIGH", "missing-script"), ("pnpm test:e2e", "HIGH", "missing-script"), ("npm start", "MEDIUM", "missing-script"), ("make tests", "HIGH", "missing-target"), ("just chekc", "HIGH", "missing-target"),
                                        ("docker compose logs worker", "HIGH", "missing-service"), ("bash scripts/release.sh", "HIGH", "missing-file"), ("python scripts/seed.py", "HIGH", "moved-file")):
            code, output = self.check({**self.FILES, "README.md": f"# Shop\n\n```sh\n{command}\n```\n"})
            self.assertEqual(self.rules(output), [(severity, rule)], f"{command}\n{output}")

    def test_runbooks_count_and_changelogs_do_not(self):
        text = "# Restart\n\n```bash\nmake restart-all\n```\n"
        self.assertEqual(self.rules(self.check({**self.FILES, "runbooks/HighLatency.md": text, "CHANGELOG.md": text, "docs/blog/old.md": text})[1]), [("HIGH", "missing-target")])

    def test_generated_targets_are_left_alone(self):
        self.assertEqual(self.rules(self.check({"Makefile": "$(foreach t,a b,$(eval $(t):;))\nx:\n", "README.md": "```sh\nmake a\nmake zzz\n```\nPython 3 is `fine`.\n"})[1]), [])


class Flags(Base):
    SCRIPT = "import argparse\np = argparse.ArgumentParser()\np.add_argument('--out-dir')\np.add_argument('-n', '--dry-run', action='store_true')\np.parse_args()\n"

    def test_flags_of_a_script(self):
        code, output = self.check({"tools/x.py": self.SCRIPT, "README.md": "```\npython tools/x.py --out-dir a --dryrun\n```\n"})
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "unknown-flag")]))
        self.assertIn("--dry-run", output)
        self.assertEqual(self.check({"tools/x.py": self.SCRIPT, "README.md": "```\npython tools/x.py --out-dir=a --dry-run -- --anything\n```\n"})[0], 0)
        self.assertEqual(self.check({"tools/x.py": self.SCRIPT.replace("parse_args", "parse_known_args"), "README.md": "```\npython tools/x.py --anything\n```\n"})[0], 0)

    def test_flags_of_the_projects_program(self):
        files = {"package.json": PACKAGE, "cli.js": "program.option('--max-retries <n>').option('--no-color').option('--region <r>')\n"}
        code, output = self.check({**files, "README.md": "```sh\nnpx shopctl sync --max-retries 3 --no-color --regoin eu\nother --whatever\n```\n"})
        self.assertEqual(self.rules(output), [("MEDIUM", "unknown-flag")])
        self.assertIn("--regoin", output)

    def test_options_that_no_page_names(self):
        options = "".join(f"program.option('--option-{c} <x>')\n" for c in "abcdefgh")
        page = "```sh\nshopctl " + " ".join(f"--option-{c} 1" for c in "abcdefg") + "\n```\n"
        output = self.check({"package.json": PACKAGE, "cli.js": options, "README.md": page})[1]
        self.assertEqual(self.rules(output), [("LOW", "undocumented-flag")])
        self.assertIn("--option-h", output)


class Variables(Base):
    def test_both_directions(self):
        secret = "sk-" + "not-a-real-one"
        code, output = self.check({"app.py": "import os\na = os.environ['SHOP_TOKEN']\nb = os.getenv('SHOP_REGION', 'eu')\nc = os.environ['SHOP_BUCKET']\nd = os.environ['PATH']\n",
                                   ".env.example": f"SHOP_TOKEN={secret}\nSHOP_OLD_KEY={secret}\nSHOP_REGION=eu\n", "README.md": "## Environment variables\n\n| Name | Meaning |\n|---|---|\n| `SHOP_REGION` | region |\n| `SHOP_REGOIN_ID` | the id |\n"})
        self.assertEqual(self.rules(output), [("LOW", "undocumented-variable"), ("MEDIUM", "dead-variable"), ("MEDIUM", "unknown-variable")], output)
        self.assertIn("SHOP_BUCKET", output)
        self.assertNotIn(secret, output)

    def test_names_that_a_library_builds(self):
        output = self.check({"settings.py": "class Settings(BaseSettings):\n    database_url: str\n    model_config = {'env_prefix': 'SHOP_'}\n", "app.ts": "const x = process.env.SHOP_ID ?? ''\n", ".env.example": "DATABASE_URL=x\nSHOP_DATABASE_URL=\nSHOP_ID=\n", "README.md": "Text `x`.\n"})[1]
        self.assertEqual(self.rules(output), [])


class Versions(Base):
    def test_runtime(self):
        for text, expected in (("Requires Node.js 18 or newer.", [("HIGH", "version-too-old")]), ("You need Node >= 20.", []), ("Prerequisites: Node 22+", [("LOW", "version-differs")]), ("We dropped support for Node 18+ last year.", []), ("Node 18 has fetch.", [])):
            self.assertEqual(self.rules(self.check({"package.json": PACKAGE, "README.md": text + "\n"})[1]), expected, text)
        self.assertEqual(self.rules(self.check({"package.json": "{}", "pyproject.toml": '[project]\nname = "x"\nrequires-python = ">=3.11"\n', "README.md": "Python 3.9+ is required.\n"})[1]), [("HIGH", "version-too-old")])

    def test_own_version(self):
        for version, expected in (("2.3.0", []), ("2.1", []), ("3.0.0", [("MEDIUM", "version-ahead")]), ("1.9.0", [("LOW", "version-behind")])):
            self.assertEqual(self.rules(self.check({"package.json": PACKAGE, "README.md": f"```sh\nnpm install shop@{version}\n```\n"})[1]), expected, version)


class Imports(Base):
    PYTHON = {"src/shop/__init__.py": "from .cart import Cart\nfrom .prices import *\n__version__ = '1'\n", "src/shop/cart.py": "class Cart: pass\ndef total(): pass\nif True:\n    LIMIT = 3\n", "src/shop/prices.py": "def discount(): pass\n", "src/shop/lazy.py": "def __getattr__(n): pass\n"}

    def test_python(self):
        good = "```python\nimport shop\nfrom shop import Cart, discount, cart, __version__\nfrom shop.cart import total, LIMIT\nfrom shop.lazy import anything\nfrom other import x\n>>> 1\n```\n"
        self.assertEqual(self.rules(self.check({**self.PYTHON, "README.md": good})[1]), [])
        code, output = self.check({**self.PYTHON, "README.md": "```python\nfrom shop import total\nfrom shop.basket import Basket\n```\n"})
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "missing-export"), ("HIGH", "missing-module")]))
        self.assertIn("src/shop/cart.py", output)
        self.assertEqual(self.rules(self.check({**self.PYTHON, "README.md": "Before version 2:\n\n```python\nfrom shop import total\n```\n"})[1]), [])

    def test_javascript(self):
        files = {"package.json": PACKAGE, "src/index.ts": "export * from './cart'\nexport { a as price, type Money } from './money'\nexport const x = 1, y = 2\nexport default function main() {}\n// export const ghost = 1\n", "src/cart.ts": "export class Cart {}\nexport async function total() {}\nexport interface Item { id: string }\n",
                 "src/money.ts": "export const a = 1\nexport type Money = number\n"}
        good = "```ts\nimport main, { Cart, total as t, type Item, price, Money, x, y } from 'shop'\nimport { z } from 'zod'\n```\n"
        self.assertEqual(self.rules(self.check({**files, "README.md": good})[1]), [])
        code, output = self.check({**files, "README.md": "```js\nimport { ghost, Carts } from 'shop'\n```\n"})
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "missing-export")] * 2))
        self.assertIn("Did you mean Cart?", output)
        self.assertEqual(self.rules(self.check({**files, "src/index.ts": "export * from 'elsewhere'\n", "README.md": "```js\nimport { ghost } from 'shop'\n```\n"})[1]), [])


class OptionsAndPaths(Base):
    def test_option_table(self):
        page = "## Options\n\n| Option | Meaning |\n|---|---|\n| `maxRetries` | a |\n| `timeoutMs` | b |\n| `region` | c |\n| `colourMode` | d |\n"
        output = self.check({"a.ts": "type O = { max_retries: number, timeoutMs: number, region: string }\n", "README.md": page})[1]
        self.assertEqual(self.rules(output), [("MEDIUM", "unknown-option")])
        self.assertIn("colourMode", output)
        self.assertEqual(self.rules(self.check({"a.ts": "nothing\n", "README.md": page + "\n`a.ts` in `src/x.ts`\n"})[1]), [])

    def test_paths(self):
        files = {"src/api/pay.ts": "", "src/lib/util.ts": "", "src/a.ts": ""}
        code, output = self.check({**files, "README.md": "Look at `src/api/pay.ts:12`, `src/api/` and `util.ts`. Create `src/new.ts`. `src/<name>.ts`, `text/html`, `src/api/refund.ts`, `src/api/util.ts`.\n"})
        self.assertEqual(self.rules(output), [])  # the line speaks of creating files
        code, output = self.check({**files, "README.md": "Look at `src/api/pay.ts:12` and `lib/util.ts`.\n\nThe logic is in `src/api/refund.ts` and `src/api/util.ts`, for `text/html`.\n"})
        self.assertEqual((code, self.rules(output)), (0, [("MEDIUM", "missing-file"), ("MEDIUM", "moved-file")]))
        self.assertIn("src/lib/util.ts", output)

    def test_tree(self):
        files = {f"src/{n}.ts": "" for n in "abcde"}
        tree = "```\nshop/\n├── src/\n│   ├── a.ts\n│   ├── b.ts      # entry\n│   ├── c.ts\n│   ├── gone.ts\n│   └── ...\n├── dist/\n└── README.md\n```\n"
        output = self.check({**files, "README.md": tree})[1]
        self.assertEqual(self.rules(output), [("MEDIUM", "tree-out-of-date")])
        self.assertIn("src/gone.ts", output)
        self.assertEqual(self.rules(self.check({**files, "README.md": tree.replace("src", "app") + "\n`src/a.ts`\n"})[1]), [])


class Modes(Base):
    def test_base_shows_only_new_drift(self):
        old = "```sh\nmake gone\n```\n"
        write(self.root, {"Makefile": "build:\n\ttrue\nlint:\n\ttrue\n", "README.md": old + "\n```sh\nmake lint\n```\n"})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "a")
        code, output = self.check({"Makefile": "build:\n\ttrue\n"}, "--base", "main")  # the code changed, not the page
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "missing-target")]))
        self.assertIn("make lint", output)
        self.assertEqual(self.check({}, "--base", "nowhere")[0], 2)

    def test_allow_and_only(self):
        page = "<!-- apei-allow: comes with the next release -->\nRun `make gone`.\n"
        code, output = self.check({"Makefile": "build:\n\ttrue\n", "README.md": page})
        self.assertEqual(code, 0)
        self.assertIn("ALLOWED", output)
        self.assertEqual(self.check({"README.md": "Run `make gone`.\n"}, "--only", "paths")[0], 2)

    def test_nothing_to_compare(self):
        self.assertEqual(self.check({"a.py": "x = 1\n"})[0], 2)
        self.assertEqual(self.check({"ünlü sayfa.md": "Only words.\n"})[0], 2)
        self.assertEqual(call_main(tool, self.root / "ünlü sayfa.md")[0], 2)


if __name__ == "__main__":
    unittest.main()
