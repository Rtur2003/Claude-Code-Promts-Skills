---
name: site-check
description: Checks a built static site before publishing - broken links and anchors, titles, canonical, hreflang, noindex left on, sitemap, JSON-LD, social images, localhost and template leftovers. Use before launching or deploying a site, blog, or docs, after a migration, or when pages do not appear in Google.
argument-hint: "[build folder] [--url https://example.com]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_site.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_site.py" *)
---

# Site check

The mistakes that cost a launch are in the built files: `noindex` from the preview environment, a canonical link to `localhost`, a language page that does not link back. Each one is a line that looks fine alone. This script reads the whole output and compares the pages with each other. It works offline.

## Run it

Build first, then:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_site.py"                                     # finds dist, out, _site, public, build ...
python3 "${CLAUDE_SKILL_DIR}/scripts/check_site.py" dist --url https://example.com/     # the address it will have
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Without `--url` the host is taken from `CNAME` or the canonical links; the last lines say what was assumed. Exit code 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = no built page was found, or something could not be read.

## What each finding means

| Rule | Severity | What to do |
|---|---|---|
| `noindex` | HIGH | Robots block the home page, most pages, or everything. Find the environment setting that writes it |
| `leftover` | HIGH, MEDIUM | `localhost`, a preview host, a starter title such as "Vite + React", `/users/undefined` in an address, lorem ipsum. In the text people read: `[object Object]`, `{{ value }}`, `$NaN`, or an element that says only "undefined". Code samples, table cells, and pages with a template library in the browser are left out |
| `canonical` | HIGH, MEDIUM | Two of them, a target that does not exist, every page pointing to the home page, or a relative address |
| `hreflang` | HIGH, MEDIUM | No link back, a wrong code, a missing page, or no entry for the page itself |
| `broken-link`, `missing-asset` | HIGH | The target is not in the build. "Upper and lower case differ" works on your computer and fails on the server |
| `broken-anchor` | MEDIUM | The page exists, the heading id does not. Common after a heading was reworded or translated |
| `json-ld` | HIGH, MEDIUM, LOW | Structured data that cannot be read, holds "undefined", has no ISO date, or lacks what Google requires for that type |
| `sitemap` | HIGH, MEDIUM, LOW | It cannot be read, lists missing pages, or contradicts `noindex` |
| `social-image`, `social-tags` | HIGH, MEDIUM, LOW | The preview picture is missing, too small, or has a relative address; `og:url` names another page than the canonical link; one of the four required tags is not there |
| `title`, `title-repeated`, `description*`, `lang`, `viewport`, `h1` | HIGH to LOW | Missing, or the same on several pages |
| `mixed-content`, `large-image`, `image-size`, `lazy-first-image` | HIGH to LOW | What slows the page or makes it jump |

A problem on many pages is one finding with a count.

## How to act on it

1. Fix the source or the site setting (`site`, `metadataBase`, `baseURL`, `url`), not the built file. One layout usually explains fifty pages.
2. Go in this order: `noindex` and `leftover`, then `canonical` and `hreflang`, then broken links and assets, then the rest.
3. For a page that moved, add a redirect and correct the links. Do not only delete the link.
4. Not every page needs a description, and not every page belongs in the sitemap. Leave deliberate choices alone and say which they are.
5. Build again and run it again. Then open the home page and one deep page from a server, not from the file system.

## Traps

- hreflang needs both directions, an entry for the page itself, and full addresses. `en-UK` and `es-419` have no effect in Google; use `en-GB` and `es` ([Google](https://developers.google.com/search/docs/specialty/international/localized-versions), read 23 December 2026).
- A canonical link is a hint, `noindex` an instruction. Google advises against `noindex` for choosing between duplicates, and against relative canonical addresses ([Google](https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls)).
- A page blocked in `robots.txt` cannot be read, so its `noindex` is not seen ([Google](https://developers.google.com/search/docs/crawling-indexing/block-indexing)). To remove a page from search, allow crawling and set `noindex`.
- Translated pages must not name the original as canonical. That takes them out of the index.
- Google shows no FAQ results since 7 May 2026 ([updates](https://developers.google.com/search/updates), read 24 December 2026). `FAQPage` markup does no harm, but do not add it for Google.
- Structured data needs what the page shows. A missing rating is not to be filled in: reviews that are made up break [Google's rules](https://developers.google.com/search/docs/appearance/structured-data/sd-policies). `Article` has no required property; `Product`, `Event`, `Recipe`, `JobPosting`, `VideoObject`, and `BreadcrumbList` have some ([gallery](https://developers.google.com/search/docs/appearance/structured-data/search-gallery)).
- Google also takes search thumbnails from `og:image` (same updates page, 2 March 2026), so a wrong preview picture shows in search too.
- [ogp.me](https://ogp.me/) requires `og:title`, `og:type`, `og:image`, and `og:url` on every page. Facebook refuses pictures under 200 by 200 pixels or over 8 MB and recommends 1200 by 630 ([Meta](https://developers.facebook.com/documentation/sharing/webmasters/images)).
- `noindex` under the name `googlebot` counts as well as under `robots`; the stricter one wins ([Google](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag)).
- GitHub Pages serves a project site below `/repository/`. Links that start with `/` then leave the site, unless the build adds the base path.

## When something else is better

- It cannot run scripts. For a page that is built in the browser, check the rendered HTML, or run Lighthouse.
- External links are not opened; `lychee` does that. Speed needs measurements in a browser, and field data from CrUX or Search Console.
- For labels, headings, and names use the `a11y-check` skill on the same folder.

## Limits

- Server settings are unknown: redirects outside `_redirects` (Netlify, Cloudflare) and `.htaccess`, and headers. `X-Robots-Tag` is not seen.
- Required properties are checked for seven types of structured data, at the top level only. Test the rest with Google's Rich Results Test.
- Links that go above the folder are taken as another part of the same server and not checked.
- About 50 pages per second; a site of 5,171 pages took two minutes.

Measured on 24 December 2026, on four published sites (Create React App, Apache DataFusion, Apache Superset, the Jekyll theme minima; 5,364 pages; the first and third were also in an earlier test, not with these rules): 18 HIGH findings. We read all: each names something that is really there. One of them, `noindex` on the home page of Create React App, is probably on purpose, because the project is retired.

## Remember

> Check the build, not the source, and check it with the address it will have.
