"""Tests for site-check (plugins/apei-web). No network, standard library only."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_a11y_check import load
from test_scripts import TempCase, call_main, write

tool = load("site-check", "check_site.py")


def page(title="Pricing - Acme", head="", body="<h1>Hi</h1>", lang="en", description="What it costs."):
    return (f'<!doctype html><html lang="{lang}"><head><title>{title}</title><meta name="description" content="{description}">'
            f'<meta name="viewport" content="width=device-width"> {head}</head>\n<body>{body}</body></html>')


class SiteCase(TempCase):
    def run_on(self, files, *args, folder="dist"):
        write(self.root / folder, files)
        code, output = call_main(tool, self.root / folder, "--format", "json", *args)
        report = json.loads(output)
        return code, sorted((f["severity"], f["rule"]) for f in report["findings"]), report

    def one(self, *args, **parts):
        """Findings of a site with one good page and one page made of parts."""
        self.number = getattr(self, "number", 0) + 1
        files = {"index.html": page("Acme", "", '<h1>Home</h1><a href="/b/">b</a>', description="Home of Acme."), "b/index.html": page(**parts)}
        return self.run_on(files, *args, folder=f"site {self.number}")


class Clean(SiteCase):
    def test_ordinary_site_is_quiet(self):
        head = ('<link rel="canonical" href="https://acme.test/{0}"><link rel="alternate" hreflang="en" href="https://acme.test/{1}"><link rel="alternate" hreflang="pt-BR" href="https://acme.test/pt/{1}">'
                '<meta property="og:title" content="x"><meta property="og:type" content="website"><meta property="og:url" content="https://acme.test/{0}"><meta property="og:image" content="https://acme.test/og.png"><link rel="stylesheet" href="/app.css?v=1">'
                '<script type="application/ld+json">{{"@context": "https://schema.org", "@type": "Organization"}}</script><script>const a = "<img src=x>";</script>')
        body = ('<h1 id="top-é">Hi</h1><!-- <a href="/gone"> --><a href="/about">About</a><a href="about.html#team">Team</a><a href="#top-%C3%A9">Up</a><a href="mailto:a@acme.test">m</a>'
                '<a href="https://other.test/x">o</a><img src="/a b.png" width="1" height="1" alt=""><a href="/">Home</a>')
        files = {
            "index.html": page("Acme", head.format("", ""), body, description="Home."), "pt/index.html": page("Acme PT", head.format("pt/", ""), '<h1>Oi</h1><a href="../">en</a>', "pt-BR", "Casa."),
            "about.html": page("About", '<link rel="canonical" href="https://acme.test/about">', '<h1>About</h1><h2 id="team">Team</h2>', description="About us."),
            "404.html": page("Not found", '<meta name="robots" content="noindex">', '<a href="nowhere">x</a>'), "old.html": '<html><head><title>Moved</title><meta http-equiv="refresh" content="0; url=/about"></head></html>',
            "app.css": "", "og.png": "", "a b.png": "", "robots.txt": "User-agent: *\nDisallow: /admin/\nUser-agent: BadBot\nDisallow: /\n",
            "sitemap.xml": '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://acme.test/</loc></url><url><loc>https://acme.test/about</loc></url><url><loc>https://acme.test/pt/</loc></url></urlset>',
            "partial.html": "<div><img src='gone.png'></div>",
        }
        code, findings, report = self.run_on(files)
        self.assertEqual((code, findings), (0, []), report["findings"])
        self.assertEqual(report["checked"], 5)

    def test_base_path_is_found(self):
        files = {"index.html": page("Docs", "", '<h1>x</h1><a href="/docs/a/">a</a><img src="/docs/x.png" width="1" height="1">'), "a/index.html": page("A", "", '<h1>x</h1><a href="/docs/">up</a>', description="A."), "x.png": ""}
        self.assertEqual(self.run_on(files)[:2], (0, []))
        files = {"index.html": page("Docs", '<link rel="canonical" href="https://acme.test/docs/">', '<h1>x</h1><a href="/docs/gone/">a</a><a href="/other-app/">o</a>')}
        files["a.html"] = page("A", "", description="A.")
        self.assertEqual(self.run_on(files, folder="b")[1], [("HIGH", "broken-link")])


class Rules(SiteCase):
    def test_head(self):
        for parts, expected in (
            ({"title": ""}, [("HIGH", "title")]), ({"title": "Vite + React"}, [("HIGH", "leftover")]), ({"title": "Create Next App"}, [("HIGH", "leftover")]), ({"title": "{{ page.title }}"}, [("HIGH", "leftover")]),
            ({"title": "Post undefined | Acme"}, [("MEDIUM", "leftover")]), ({"title": "Checking for null values"}, []), ({"title": "Acme"}, [("MEDIUM", "title-repeated")]),
            ({"description": "Home of Acme."}, [("LOW", "description-repeated")]), ({"description": ""}, [("LOW", "description")]), ({"lang": ""}, [("MEDIUM", "lang")]),
            ({"body": "<p>x</p>"}, [("LOW", "h1")]), ({"body": "<h1>x</h1><p>Lorem ipsum dolor</p>"}, [("MEDIUM", "leftover")]),
        ):
            self.assertEqual(self.one(**parts)[1], expected, parts)

    def test_canonical(self):
        link = '<link rel="canonical" href="{}">'
        for hrefs, expected in ((["https://acme.test/b/"], []), (["/b/"], [("MEDIUM", "canonical")]), (["http://localhost:4321/b/"], [("HIGH", "leftover")]), (["https://acme.test/c/"], [("HIGH", "canonical")]),
                                (["https://acme.test/b/", "https://acme.test/"], [("HIGH", "canonical")]), (["https://acme-git-main.vercel.app/b/"], [("HIGH", "leftover")])):
            self.assertEqual(self.one("--url", "https://acme.test/", head="".join(map(link.format, hrefs)))[1], expected, hrefs)
        home = link.format("https://acme.test/")
        files = {"index.html": page("Acme", home, description="Home."), "a.html": page("A", home, description="A."), "b.html": page("B", home, description="B.")}
        self.assertEqual(self.run_on(files)[1], [("HIGH", "canonical")])

    def test_robots(self):
        block = '<meta name="robots" content="noindex, nofollow">'
        self.assertEqual(self.run_on({"index.html": page(head=block)})[1], [("HIGH", "noindex")])
        code, findings, report = self.one(head=block)
        self.assertEqual((code, findings), (0, []))
        self.assertIn("noindex is set on 1 of 2", report["notes"][0])
        self.assertEqual(self.run_on({"index.html": page(), "robots.txt": "User-agent: *\nDisallow: /\n"}, folder="b")[1], [("HIGH", "noindex")])

    def test_hreflang(self):
        def site(codes_en, codes_de, folder):
            links = lambda codes: "".join(f'<link rel="alternate" hreflang="{c}" href="https://acme.test/{h}">' for c, h in codes)
            canonical = '<link rel="canonical" href="https://acme.test/{}">'
            return self.run_on({"index.html": page("A", canonical.format("") + links(codes_en), description="A."), "de/index.html": page("B", canonical.format("de/") + links(codes_de), lang="de", description="B.")}, folder=folder)[1]
        both = [("en", ""), ("de", "de/"), ("x-default", "")]
        self.assertEqual(site(both, both, "a"), [])
        self.assertEqual(site(both, [], "b"), [("HIGH", "hreflang")])
        self.assertEqual(site(both, [("de", "de/")], "c"), [("HIGH", "hreflang")])
        self.assertEqual(site([*both, ("en-UK", "")], both, "d"), [("HIGH", "hreflang")])
        self.assertEqual(site([*both, ("fr", "fr/")], both, "e"), [("HIGH", "hreflang")])
        self.assertEqual(site([("de", "de/")], both, "f"), [("MEDIUM", "hreflang")])
        for code, good in {"en": True, "pt-BR": True, "zh-Hant-TW": True, "es-419": False, "x-default": True, "en_US": False, "jp": False, "en-UK": False, "english": False, "xx": False, "de-EU": False}.items():
            self.assertEqual(not tool.code_problem(code), good, code)

    def test_links_and_assets(self):
        for body, expected in (
            ('<h1>x</h1><a href="/gone">x</a>', [("HIGH", "broken-link")]), ('<h1>x</h1><a href="/#nope">x</a>', [("MEDIUM", "broken-anchor")]), ('<h1>x</h1><a href="#">x</a><a href="#top">x</a><a href="#:~:text=a">x</a>', []),
            ('<h1>x</h1><img src="gone.png" width="1" height="1">', [("HIGH", "missing-asset")]), ('<h1>x</h1><script src="http://cdn.test/a.js"></script>', [("HIGH", "mixed-content")]),
            ('<h1>x</h1><img src="http://cdn.test/a.png" width="1" height="1">', [("MEDIUM", "mixed-content")]), ('<h1>x</h1><script src="http://localhost:3000/a.js"></script>', [("HIGH", "leftover")]),
            ('<h1>x</h1><a href="http://localhost:3000">Try it</a>', [("MEDIUM", "leftover")]), ('<h1>x</h1><a href="http://localhost:3000">http://localhost:3000</a>', []), ('<h1>x</h1><a href="/api/login">x</a>', []),
            ('<h1>x</h1><img src="data:image/png;base64,x">', []), ('<h1>x</h1><img src="https://cdn.test/a.png">', [("LOW", "image-size")]),
            ('<h1>x</h1><img src="https://cdn.test/a.png" width="900" height="600" loading="lazy" alt="">', [("LOW", "lazy-first-image")]),
        ):
            self.assertEqual(self.one(body=body)[1], expected, body)

    def test_case_and_redirects(self):
        files = {"index.html": page("A", "", '<h1>x</h1><a href="/About">x</a><a href="/go/x">y</a>'), "about.html": page("B", description="B."), "_redirects": "/go/* https://other.test/:splat 302\n"}
        code, findings, report = self.run_on(files)
        self.assertEqual(findings, [("HIGH", "broken-link")])
        self.assertIn("upper and lower case differ", report["findings"][0]["message"])
        links = '<h1>x</h1><a href="/old">x</a><a href="/blog/2020/">y</a><a href="/tag/a">z</a><a href="/gone">g</a>'
        rules = "RewriteEngine On\nRewriteRule ^(.*)$ https://acme.test/$1 [R,L]\nRewriteRule ^old$ / [R=301,L]\nRedirect 301 /blog/ https://blog.acme.test/\nRedirectMatch ^/tag/ /\n"
        self.assertEqual(self.run_on({"index.html": page("A", "", links), "b.html": page("B", description="B."), ".htaccess": rules}, folder="apache")[1], [("HIGH", "broken-link")])

    def test_social_image_and_json_ld(self):
        og = '<meta property="og:title" content="x"><meta property="og:image" content="{}">'
        for head, expected in ((og.format("https://acme.test/gone.png"), [("HIGH", "social-image")]), (og.format("http://localhost:3000/og.png"), [("HIGH", "leftover")]), (og.format("https://cdn.test/og.png"), []),
                               ('<meta property="og:title" content="x">', [("LOW", "social-image")]), ('<script type="application/ld+json">{"@context": "x",}</script>', [("HIGH", "json-ld")]),
                               ('<script type="application/ld+json">{"name": "x"}</script>', [("MEDIUM", "json-ld")]), ('<script type="application/ld+json">{"@context": "x", "@type": "y", "url": "http://localhost:80"}</script>', [("HIGH", "leftover")])):
            self.assertEqual([f for f in self.one("--url", "https://acme.test", head=head)[1] if f[1] != "social-tags"], expected, head)

    def test_sitemap(self):
        entry = "<url><loc>https://acme.test/{}</loc></url>"
        xml = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{}</urlset>'
        base = {"index.html": page("A", description="A."), "b.html": page("B", '<meta name="robots" content="noindex">', description="B.")}
        for content, expected in ((xml.format(entry.format("")), []), (xml.format(entry.format("") + entry.format("gone")), [("MEDIUM", "sitemap")]), (xml.format(entry.format("") + entry.format("b")), [("MEDIUM", "sitemap")]),
                                  (xml.format("<url>"), [("HIGH", "sitemap")]), (xml.format("<url><loc>http://localhost:4321/</loc></url>"), [("HIGH", "leftover")])):
            self.number = getattr(self, "number", 0) + 1
            self.assertEqual(self.run_on({**base, "sitemap.xml": content}, "--url", "https://acme.test", folder=f"m{self.number}")[1], expected, content)

    def test_sitemap_names_the_host_when_no_page_does(self):
        files = {"index.html": page("A", body='<h1>A</h1><a href="/b">b</a>', description="A."), "b.html": page("B", description="B."),
                 "sitemap.xml": "<urlset><url><loc>https://acme.test/</loc></url><url><loc>https://acme.test/b</loc></url><url><loc>https://acme.test/gone</loc></url></urlset>"}
        self.assertEqual(self.run_on(files)[1], [("MEDIUM", "sitemap")])

    def test_large_image(self):
        files = {"index.html": page(body='<h1>x</h1><img src="big.png" width="1" height="1">')}
        write(self.root / "dist", files)
        (self.root / "dist/big.png").write_bytes(b"\0" * 2_100_000)
        self.assertEqual(self.run_on(files)[1], [("MEDIUM", "large-image")])


class Folders(SiteCase):
    def test_nothing_built(self):
        self.assertEqual(call_main(tool, self.root / "missing")[0], 2)
        (self.root / "empty").mkdir()
        self.assertEqual(call_main(tool, self.root / "empty")[0], 2)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        code, output = call_main(tool)
        self.assertEqual(code, 2, output)
        self.assertIn("build it first", output)
        write(self.root / "out", {"index.html": page()})
        code, output = call_main(tool)
        self.assertEqual(code, 0, output)

    def test_source_page_of_create_react_app_is_not_the_build(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        write(self.root, {"public/index.html": page(head='<link rel="icon" href="%PUBLIC_URL%/i.png">'), "build/index.html": page(head='<meta name="robots" content="noindex">')})
        code, output = call_main(tool)
        self.assertEqual(code, 1, output)
        self.assertIn("build/index.html", output)

    def test_site_in_one_subfolder(self):
        code, _, report = self.run_on({"output/index.html": page()}, folder="wrapper é")
        self.assertEqual(code, 0)
        self.assertIn("checked", report["notes"][0])


class Leftovers(SiteCase):
    def leftovers(self, **parts):
        return [(f["severity"], f["evidence"]) for f in self.one(**parts)[2]["findings"] if f["rule"] == "leftover"]

    def test_values_that_were_not_filled_in(self):
        self.assertEqual(self.leftovers(body="<h1>Hi</h1><p>Hello {{ user.name }}, welcome</p>"), [("MEDIUM", "{{ user.name }}")])
        self.assertEqual(self.leftovers(body="<h1>Hi</h1><li>[object Object]</li>"), [("HIGH", "[object Object]")])
        for text in ("<span>undefined</span>", "<time>Invalid Date</time>", "<b>$NaN</b>"):
            self.assertEqual([f[0] for f in self.leftovers(body=f"<h1>Hi</h1>{text}")], ["MEDIUM"], text)
        for text in ('<a href="/users/undefined">a</a>', '<img src="{{ image }}" width="1" height="1">', '<a href="[object Object]">a</a>'):
            self.assertEqual([f[0] for f in self.leftovers(body=f"<h1>Hi</h1>{text}")], ["HIGH"], text)

    def test_pages_that_talk_about_such_values(self):
        for text in ("<p>The value is undefined until you call it, or null.</p>", "<code>{{ name }}</code>", "<pre>[object Object]</pre>", "<table><tr><td>undefined</td></tr></table>", '<div class="highlight"><span>{{ x }}</span></div>',
                     '<div id="app" v-cloak><p>{{ message }}</p></div>', '<p>{{ message }}</p><script>new Vue({ el: "#app" })</script>', '<a href="/">undefined behaviour in C</a>', "<p>Write {{ }} around it.</p>"):
            self.assertEqual(self.leftovers(body=f"<h1>Hi</h1>{text}"), [], text)

    def test_noindex_pages_are_read_too(self):
        self.assertEqual([f[0] for f in self.leftovers(title="Vite + React", head='<meta name="robots" content="noindex">')], ["HIGH"])
        self.assertEqual([f[0] for f in self.leftovers(title="Hi {{ page.title }}", head='<meta name="googlebot" content="noindex">')], ["HIGH"])
        code, findings, report = self.run_on({"index.html": page(head='<meta name="googlebot" content="noindex">')}, folder="g")
        self.assertIn(("HIGH", "noindex"), findings)


class Shares(SiteCase):
    def rules(self, head, files=()):
        self.number = getattr(self, "number", 0) + 1
        pages = {"index.html": page("Acme", "", '<h1>Home</h1><a href="/b/">b</a>', description="Home of Acme."), "b/index.html": page(head=head), **dict(files)}
        write(self.root / f"share {self.number}", {n: t for n, t in pages.items() if isinstance(t, str)})
        for name, data in dict(files).items():
            if isinstance(data, bytes):
                (self.root / f"share {self.number}" / name).write_bytes(data)
        output = call_main(tool, self.root / f"share {self.number}", "--format", "json", "--url", "https://acme.test")[1]
        return [(f["severity"], f["rule"], f["message"]) for f in json.loads(output)["findings"] if f["rule"] in ("json-ld", "social-tags", "social-image")]

    def data(self, **node):
        return self.rules(f'<script type="application/ld+json">{json.dumps({"@context": "https://schema.org", **node})}</script>')

    def test_open_graph(self):
        tags = '<meta property="og:title" content="x"><meta property="og:type" content="website"><meta property="og:image" content="https://acme.test/og.png">'
        png = lambda w, h: b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + b"\x08\x06\0\0\0"
        found = self.rules(tags, {"og.png": png(1200, 630)})
        self.assertEqual([f[:2] for f in found], [("LOW", "social-tags")])
        self.assertIn("but not og:url", found[0][2])
        whole = tags + '<meta property="og:url" content="https://acme.test/b/"><link rel="canonical" href="https://acme.test/b/">'
        self.assertEqual(self.rules(whole, {"og.png": png(1200, 630)}), [])
        self.assertEqual([f[:2] for f in self.rules(whole.replace('url" content="https://acme.test/b/', 'url" content="https://acme.test/'), {"og.png": png(1200, 630)})], [("MEDIUM", "social-tags")])
        self.assertIn("150 by 90 pixels", self.rules(whole, {"og.png": png(150, 90)})[0][2])

    def test_picture_sizes(self):
        jpeg = b"\xff\xd8\xff\xe0\0\x04ab\xff\xc0\0\x11\x08" + (630).to_bytes(2, "big") + (1200).to_bytes(2, "big") + b"\x03" + b"\0" * 20
        webp = b"RIFF\0\0\0\0WEBPVP8X\x0a\0\0\0\0\0\0\0" + (1199).to_bytes(3, "little") + (629).to_bytes(3, "little") + b"\0" * 8
        for data, size in ((jpeg, (1200, 630)), (webp, (1200, 630)), (b"GIF89a" + (300).to_bytes(2, "little") * 2 + b"\0\0", (300, 300)), (b"<svg/>", None)):
            path = self.root / "picture"
            path.write_bytes(data)
            self.assertEqual(tool.share_data.image_size(path), size)

    def test_required_properties(self):
        self.assertEqual([f[0] for f in self.data(**{"@type": "Event", "name": "Fair", "startDate": "2027-01-05"})], ["MEDIUM"])
        self.assertEqual([f[0] for f in self.data(**{"@type": "Product", "name": "Lamp"})], ["LOW"])
        self.assertEqual([f[0] for f in self.data(**{"@graph": [{"@type": "Recipe", "name": "Soup"}]})], ["MEDIUM"])
        self.assertEqual([f[0] for f in self.data(**{"@type": "Article", "headline": "x", "datePublished": "24.12.2026"})], ["MEDIUM"])
        self.assertEqual([f[0] for f in self.data(**{"@type": "Organization", "name": "undefined"})], ["HIGH"])
        self.assertEqual([f[0] for f in self.data(**{"@type": "FAQPage", "mainEntity": []})], ["LOW"])
        steps = [{"@type": "ListItem", "position": 1, "name": "Home", "item": "https://acme.test/"}, {"@type": "ListItem", "position": 2, "name": "B"}]
        self.assertEqual(self.data(**{"@type": "BreadcrumbList", "itemListElement": steps}), [])  # the last step needs no address
        self.assertEqual([f[0] for f in self.data(**{"@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": "Home"}, steps[1]]})], ["MEDIUM"])

    def test_structured_data_that_is_fine(self):
        for node in ({"@type": "Article", "headline": "The undefined null problem", "datePublished": "2026-12-24T09:00:00+01:00"}, {"@type": "Organization"}, {"@type": "WebSite", "name": "x", "publisher": {"@type": "Product", "name": "y"}},
                     {"@type": ["Product", "Thing"], "name": "Lamp", "offers": {"@type": "Offer", "price": 0}}, {"@type": "Product", "@id": "#lamp"}, {"@type": "JobPosting", "title": "a", "description": "b", "datePosted": "2026-12-01", "hiringOrganization": "c", "applicantLocationRequirements": {}, "jobLocation": "d"}):
            self.assertEqual(self.data(**node), [], node)


if __name__ == "__main__":
    unittest.main()
