"""Tests for doc-link-audit. The first fixture is one README of ordinary Markdown in which nothing is broken."""

import gc
import io
import json
import socket
import unittest
import urllib.error
import warnings
from pathlib import Path
from unittest import mock

from test_scripts import TempCase, call_main, load, write

tool = load("doc-link-audit", "check_links.py")
requests_tool = load("doc-link-audit", "request_links.py")
TICKS = "`" * 3

ORDINARY = """# Title

[a](docs/my%20page/b.md) [b](<docs/my page/b.md>) [c](docs/a.md "Tip") [c2](docs/a.md 'Tip') [d](docs/x_(y).md)
[e](/docs/a.md) [f](docs/a.md?plain=1#L3) [g](tel:+123) [h](ftp://x.example/y) [i](MAILTO:a@b.example)
[j](#custom) [k](#user-content-title) [l](#caf%C3%A9-menu) [m](#setext-heading) [n](#top) [o](docs/) [p](docs/a.md#with-code-and-a-link)
[q](docs\\/a.md) [r](docs/a.md#title-1) ![pic](docs/pic.png) [![badge](docs/pic.png)](docs/a.md) [s](../../issues) [t](docs/a.md#dash--em)
\\[not a link](nowhere1.md) `[code](nowhere2.md)` ``[code ` more](nowhere3.md)`` <https://x.example/[a](nowhere4.md)>
<a href="#content-someone" title="Content">x</a>
[u][ref] [v][] [ref2] [w]({{ site.url }}/x.md) a[1](https://x.example) f(x)[y](z y.md)

<a id="custom"></a>
<!-- [hidden](nowhere5.md) -->
<!--
[hidden](nowhere6.md)
-->

Setext heading
--------------

## Café menu

~~~md
[x](nowhere7.md)
~~~

````md
```
[x](nowhere8.md)
```
[x](nowhere9.md)
````

- item

  FENCE
  [x](nowhere10.md)
  FENCE

      [x](nowhere11.md)

- [ok](docs/a.md)
    - [nested, not code](docs/a.md)

End of the list.

    [indented code](nowhere12.md)

> FENCE
> [x](nowhere13.md)
> FENCE

<pre>
[x](nowhere14.md)
</pre>

[ref]: docs/a.md "title"
[v]: <docs/my page/b.md>
[ref2]: https://x.example
[^1]: A footnote about nothing.md
""".replace("FENCE", TICKS)
PAGE = "# Title\n\n## Title\n\n## With `code` and *a* [link](https://x.example)\n\n## Dash \u2014 em\n"


class DocLinks(TempCase):
    def audit(self, files, *args):
        write(self.root, files)
        code, out = call_main(tool, self.root, "--format", "json", *args)
        if not out.lstrip().startswith("{"):
            return code, out
        data = json.loads(out)
        return code, [(f["rule"], f["path"], f["line"]) for f in data["findings"]], data

    def rules(self, text, *args, **files):
        """Rules reported for README.md next to one page with two headings."""
        return [rule for rule, path, _ in self.audit({"README.md": text, "docs/a.md": PAGE, **files}, *args)[1] if path == "README.md"]

    def test_ordinary_markdown_is_clean(self):
        code, found, _ = self.audit({"README.md": ORDINARY, "docs/a.md": PAGE, "docs/my page/b.md": "x", "docs/x_(y).md": "x", "docs/pic.png": "x"})
        self.assertEqual((code, found), (0, []))

    def test_what_it_catches(self):
        text = f"""# A

[gone](c.md)
[spaced](docs/my page/b.md)
[anchor](docs/a.md#nope) [same](#nope)
[case](Docs/a.md)
[x][r2] and [y][r3]
<a href="gone.html">x</a> <img src='gone.png' alt="">
![image](docs/gone.png)
- item [multi
  line](gone2.md)

{TICKS}
[code](no.md)
{TICKS}
[after a fence](gone3.md)

[r2]: none.md
"""
        code, found, data = self.audit({"README.md": text, "docs/a.md": PAGE, "docs/my page/b.md": "x"})
        self.assertEqual(code, 1)
        self.assertEqual(sorted((line, rule) for rule, path, line in found), [
            (3, "broken-link"), (4, "space-in-target"), (5, "broken-anchor"), (5, "broken-anchor"), (6, "wrong-case"), (7, "undefined-reference"),
            (8, "broken-link"), (8, "broken-link"), (9, "broken-link"), (10, "broken-link"), (16, "broken-link"), (18, "broken-link")])

    def test_headings(self):
        page = tool.Page("# Use the `foo_bar()` API!\n\n## :rocket: Go\n\n## _Emphasis_ and snake_case\n\n## 1. First step\n\n## 1. First step\n\n## Emoji \U0001f680 here\n"
                         "\n## A &amp; B\n\n## हिन्दी\n\n## Explicit {#my-id}\n\n```\n# not one\n```\n\n    # not one either\n\n## Closed ##\n\n| <script type=\"x\"> | in a cell |\n\n### [`cypress-author`](./a) (--scope app)\n")
        self.assertEqual(page.anchors(), {"use-the-foo_bar-api", "rocket-go", "emphasis-and-snake_case", "1-first-step", "1-first-step-1", "emoji--here", "a--b", "हिन्दी",
                                          "my-id", "explicit", "closed", "cypress-author---scope-app"})

    def test_html_headings(self):
        self.assertEqual(tool.Page("## Same\n\n<h2 align=center>Same</h2>\n\n<h3>\n  <b>Two</b> words\n</h3>\n").anchors(), {"same", "same-1", "two-words"})

    def test_repeated_heading_that_meets_a_real_one(self):
        self.assertEqual(tool.Page("# a\n# a\n# a-1\n").anchors(), {"a", "a-1", "a-1-1"})

    def test_an_open_fence_ends_with_its_container(self):
        self.assertEqual(self.rules(f"> {TICKS}\n> [x](no.md)\n\n[real](gone.md)\n"), ["broken-link"])
        self.assertEqual(self.rules(f"- {TICKS}\n  [x](no.md)\n\n[real](gone.md)\n"), ["broken-link"])
        self.assertEqual(self.rules(f"{TICKS}\n[x](no.md)\n\n[still code](gone.md)\n"), [])
        self.assertEqual(self.rules(f"??? note\n    {TICKS}\n    [x](no.md)\n    {TICKS}\n\n[real](gone.md)\n"), ["broken-link"])
        self.assertEqual(self.rules(f"{TICKS}js one-line{TICKS} [real](gone.md)\n"), ["broken-link"])

    def test_anchor_spelling(self):
        code, found, data = self.audit({"README.md": "# Big Title\n\n[x](#Big-Title) [y](#big_title)\n"})
        self.assertEqual([rule for rule, *_ in found], ["broken-anchor", "anchor-case"])
        self.assertIn("Did you mean #big-title?", data["findings"][0]["message"])

    def test_hints(self):
        _, _, data = self.audit({"README.md": "[x](docs/a) [y](old/moved.md) [z](docs/aa.md)\n", "docs/a.md": PAGE, "new/moved.md": "x"})
        messages = " ".join(f["message"] for f in data["findings"])
        for expected in ("There is a a.md", "The file is now at new/moved.md", "Did you mean a.md?"):
            self.assertIn(expected, messages)

    def test_site_generators(self):
        site = {"mkdocs.yml": "site_name: x\n", "docs/guide/one.md": "# One\n\n## A, B - C\n\n[two](../two) [html](../two.html) [route](/api/reference/) [root](/guide/one) [slug](#a-b-c) [bad](gone.md)\n",
                "docs/two.md": "# Two\n", "README.md": "[two](docs/two)\n"}
        code, found, data = self.audit(site)
        self.assertEqual((code, sorted(found)), (1, [("broken-link", "README.md", 1), ("broken-link", "docs/guide/one.md", 5)]))
        self.assertTrue(any("1 link(s) to routes of a website" in note for note in data["notes"]))

    def test_nothing_checked_is_not_clean(self):
        self.assertEqual(self.audit({})[0], 2)
        self.assertEqual(call_main(tool, self.root / "missing")[0], 2)
        write(self.root, {"a.md": "x"})
        self.assertEqual(call_main(tool, self.root, "--exclude", ".*")[0], 2)
        with self.assertRaises(SystemExit) as stop:
            call_main(tool, self.root, "--exclude", "(")
        self.assertEqual(stop.exception.code, 2)

    def test_odd_files(self):
        (self.root / "latin 1 é.md").write_bytes("# Übersicht\n\n[x](gone.md)\n".encode("latin-1"))
        (self.root / "binary.md").write_bytes(b"\x00\x01\x02")
        code, out = call_main(tool, self.root)
        self.assertEqual(code, 1, out)
        self.assertIn("binary.md", out)
        write(self.root, {"one.md": "[x](gone.md)\n"})
        self.assertEqual(call_main(tool, self.root / "one.md")[0], 1)

    def test_orphans(self):
        files = {"README.md": "[a](docs/)\nSee `guide/named.md`.\n", "docs/index.md": "# I\n", "guide/named.md": "x", "guide/lost.md": "x", "agents/x.md": "---\nname: x\ndescription: y\n---\n", ".github/pull_request_template.md": "x"}
        code, found, data = self.audit(files, "--strict")
        self.assertEqual((code, found), (0, []))
        self.assertIn("1 page(s) that no other page links to", data["notes"][0])
        self.assertEqual(self.audit(files, "--orphans")[:2], (0, [("orphan-page", "guide/lost.md", 0)]))
        self.assertEqual(self.audit(files, "--orphans", "--strict")[0], 1)

    def test_accepted_with_a_reason(self):
        self.assertEqual(self.audit({"README.md": "<!-- apei-allow: the file is generated at build time -->\n[x](api.md)\n"})[:2], (0, []))

    def test_the_offline_check_makes_no_request(self):
        write(self.root, {"README.md": "[a](https://ok.example.dev/x)\n"})
        source = Path(tool.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"import (?:urllib\.request|socket|http)", "it is approved in advance, so it must not be able to")
        code, out = call_main(tool, self.root, "--check-external")
        self.assertEqual(code, 2)
        self.assertIn("request_links.py", out)
        front = (Path(tool.__file__).parent.parent / "SKILL.md").read_text(encoding="utf-8").split("\n---\n")[0]
        self.assertNotIn("request_links", front)
        self.assertIn('scripts/check_links.py" *)', front)

    def ask(self, text, answers, *args):
        """`answers` maps a part of an address to an HTTP code. Records what was asked."""
        write(self.root, {"README.md": text})
        asked = []

        def fake(request, timeout):
            asked.append(request.full_url)
            for part, code in answers.items():
                if part in request.full_url:
                    raise urllib.error.HTTPError(request.full_url, code, "x", {}, io.BytesIO())
            return mock.MagicMock()
        opener = mock.MagicMock()
        opener.open = fake
        with mock.patch.object(requests_tool, "opener_for", lambda url: (opener, False)):
            code, out = call_main(requests_tool, self.root, *args)
        return code, out, asked

    def test_external(self):
        text = "[a](https://ok.example.dev/x) <https://dead.example.dev/y>\n[b](https://busy.example.dev) [c](http://localhost:3000) [d](https://example.com/z)\n"
        code, out, asked = self.ask(text, {"dead": 404, "busy": 429})
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("[dead-url]"), 1)
        self.assertIn("HTTP 429", out)
        self.assertFalse([url for url in asked if "localhost" in url or "example.com" in url])
        code, out, asked = self.ask(text, {}, "--list")
        self.assertEqual((code, asked), (0, []))
        self.assertIn("ok.example.dev", out)
        self.assertEqual(self.ask("[b](https://busy.example.dev)\n", {"busy": 503})[0], 2, "no answer at all is not a pass")
        self.assertEqual(self.ask("[b](https://a.busy.dev)\n", {}, "--skip-host", "busy.dev")[2], [])

    def test_addresses_that_are_never_asked(self):
        bad = ["http://127.0.0.1/x", "http://10.0.0.5/?q=text", "http://192.168.1.1", "http://172.20.0.1", "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://[::1]/", "http://[fe80::1]/",
               "http://[fd00::1]/", "http://[::ffff:10.0.0.5]/", "http://[64:ff9b::a00:5]/", "http://2130706433/", "http://0x7f.1/", "http://intranet/wiki", "http://printer.local/", "http://db.corp/", "http://router.home.arpa/",
               "https://me:word@ok.example.dev/", "http://0.0.0.0/"]
        for url in bad:
            with self.assertRaises(requests_tool.Refused, msg=url):
                requests_tool.check_address(url)
        for url in ("https://ok.example.dev/x?y=1", "http://8.8.8.8/", "https://xn--bcher-kva.example.dev", "http://[2606:4700::1111]/", "https://ok.example.dev:8443/"):
            requests_tool.check_address(url)
        code, out, asked = self.ask(" ".join(f"[a](<{url}>)" for url in bad) + " [b](https://ok.example.dev)\n", {})
        self.assertEqual((code, asked), (0, ["https://ok.example.dev"]), out)

    def test_a_name_or_a_redirect_that_leads_inside(self):
        """A real server on this machine plays the public one; every other address counts as what it is."""
        import http.server
        import threading
        seen = []

        class Server(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                seen.append((self.headers["Host"].split(":")[0], self.path))
                where = {"/meta": "http://169.254.169.254/latest", "/name": f"http://inside.example.dev:{port}/x", "/file": "file:///etc/hosts", "/fine": "/end"}.get(self.path)
                self.send_response(302 if where else 200)
                if where:
                    self.send_header("Location", where)
                self.end_headers()
            do_GET = do_HEAD

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Server)
        port = server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        places = {"ok.example.dev": "127.0.0.1", "inside.example.dev": "10.0.0.5"}
        real = requests_tool.public
        with mock.patch.object(requests_tool.socket, "getaddrinfo", lambda host, port, **_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (places[host], port))]), \
                mock.patch.object(requests_tool, "public", lambda address: address == "127.0.0.1" or real(address)), \
                mock.patch.object(requests_tool.urllib.request, "getproxies", dict):
            self.assertEqual(requests_tool.ask(f"http://ok.example.dev:{port}/fine"), (None, False))
            self.assertEqual(requests_tool.ask(f"http://ok.example.dev:{port}/file"), ("HTTP 302", False))
            gc.collect()  # what earlier tests left behind
            for path in ("/meta", "/name"):
                problem, gone = requests_tool.ask(f"http://ok.example.dev:{port}{path}")
                self.assertIn("not asked", problem, path)
                self.assertFalse(gone)
            with warnings.catch_warnings(record=True) as left_open:
                warnings.simplefilter("always")
                gc.collect()
            self.assertEqual([str(warning.message) for warning in left_open], [], "the answer to a refused redirect stays open")
            self.assertIn("private", requests_tool.ask(f"http://inside.example.dev:{port}/")[0])
        self.assertEqual({host for host, _ in seen}, {"ok.example.dev"})

    def test_placeholders_and_website_routes(self):
        text = "[a](url) [b](<URL>) [c]($diff_url) [d]({candidate}) [e](https://...) [f](path/to/...) [g][ref](`code`)\n\n[ref]: https://x.example\n"
        self.assertEqual(self.rules(text), [])
        self.assertEqual(self.rules("[a](/pricing) [b](/Users/me/x.py) [c](/docs/gone.md)\n"), ["broken-link", "broken-link", "root-relative-link"])
        self.assertEqual(self.rules("x\n", **{"page.mdx": "[a](/pricing)\n"}), [])
        self.assertEqual(self.audit({"README.md": "x", "page.mdx": "[a](/pricing)\n"})[1], [])
        code, found, _ = self.audit({"docs/one.md": "[a](../a/) [b](../gone/)\n"})
        self.assertEqual((code, found), (1, [("broken-link", "docs/one.md", 1), ("site-link", "docs/one.md", 1)]))

    def test_what_generators_add(self):
        files = {"mkdocs.yml": "x", "docs/a.md": "# A\n\n[x](#manual) [y](api.md#pkg.Class) [z](tabs.md#one)\n\n## Manual *\u200b*{.chip}\n", "docs/api.md": "# API\n\n::: pkg.Class\n",
                 "docs/tabs.md": '# T\n\n=== "One"\n\n    text\n', "docs/b.md": "[x](a.md#nope)\n"}
        self.assertEqual(self.audit(files)[1], [("broken-anchor", "docs/b.md", 1)])

    def test_rust_and_elixir_docs(self):
        self.assertEqual(self.rules("[a](crate::Router) [b](super) [c](std::fmt)\n"), [])
        files = {"mix.exs": "{:ex_doc, \"~> 0.34\"}", "guides/one.md": "[x](two.md) [y](two.html) [z](gone.md)\n", "guides/deep/two.md": "x"}
        self.assertEqual([r for r, *_ in self.audit({"README.md": "x", **files})[1]], ["broken-link"])

    def test_an_anchor_on_the_page_next_to_it(self):
        code, found, _ = self.audit({"d/a.md": "[x](#limits)\n", "d/b.md": "# Limits\n"})
        self.assertEqual((code, found), (0, [("anchor-elsewhere", "d/a.md", 1)]))

    def test_a_web_app_in_a_folder(self):
        page = "[a](/pricing) [b](~/assets/x.gif) [c](../../blob/main/x.md)\n"
        self.assertEqual([r for r, *_ in self.audit({"README.md": "x", "web/svelte.config.js": "", "web/content/a.md": page})[1]], ["broken-link"])
        self.assertEqual(self.audit({"web/content/a.md": "x", ".github/pull_request_template.md": "[c](../blob/main/x.md)\n"})[1], [])

    def test_a_symbolic_link_to_a_page(self):
        write(self.root, {"README.md": "[a](docs/a.md)\n", "docs/a.md": "x", "packages/x/package.json": "{}"})
        try:
            (self.root / "packages/x/README.md").symlink_to(self.root / "README.md")
        except OSError:
            self.skipTest("no permission to create symbolic links")
        self.assertEqual(self.audit({})[:2], (0, []))

    def test_long_input_is_linear(self):
        import time
        started = time.monotonic()
        for text in ("[" * 60000, "[a](" * 20000, "<a " * 40000, "`" * 60000 + "a", "* " * 30000, "> " * 30000, "[x](a.md 'b" * 9000, "<!--" * 20000, "a\n" * 60000 + "===\n", "_a " * 20000):
            page = tool.Page(text)
            list(page.links())
            page.anchors()
        write(self.root, {"README.md": "x\n", "a.md": "a" * 400_000 + "\n", "b.md": "a/" * 200_000 + "\n", "c.md": "see a.md and docs/b.md, x.markdown\n"})
        code, out = call_main(tool, self.root, "--orphans")
        self.assertIn("orphan-page] no other", out)
        self.assertNotIn("a.md  [orphan", out)
        self.assertLess(time.monotonic() - started, 20)


if __name__ == "__main__":
    unittest.main()
