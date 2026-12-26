# Example: a small site before launch

> **Recorded on 24 December 2026.** The bakery and its site are invented for this example. The tool outputs are real; long messages are shortened.

**For:** people who publish websites, with or without a developer.
**Skills:** [`site-check`](../../../plugins/apei-web/skills/site-check/SKILL.md), [`a11y-check`](../../../plugins/apei-web/skills/a11y-check/SKILL.md), [`locale-check`](../../../plugins/apei-web/skills/locale-check/SKILL.md), [`theme-contrast`](../../../plugins/apei-web/skills/theme-contrast/SKILL.md)

## The task

A bakery has a page in English and one in Turkish. Both look right in the browser. The question is: "Can this go live?"

With the plugin you ask in those words. Claude picks the checks and runs them. This page shows what happens underneath.

## Analyze: four checks, no browser

The finished pages, as a search engine and a visitor will get them:

```text
$ check_site.py dist --url https://bakery.example/
site-check: 3 high, 0 medium; 2 pages checked
HIGH   dist/index.html:6  [noindex] robots noindex keeps this out of search results.
       If this is the public site, a setting for a preview build was left on.
HIGH   dist/index.html:9  [leftover] The canonical link points to a development server.
         http://localhost:4321/
HIGH   dist/index.html:18  [broken-link] The target is not in the build.
         /menu.html
```

People who use a keyboard or a screen reader:

```text
$ check_a11y.py dist
HIGH   dist/index.html:17  [img-alt] This <img> has no alt attribute, so a screen reader reads the file name or nothing.
HIGH   dist/index.html:19  [click-no-keyboard] This <div> reacts to a click but not to the keyboard.
         Show on map
MEDIUM dist/index.html:20  [input-label] The only label of this <input> is its placeholder,
       which disappears as soon as someone types.
```

The Turkish texts, compared with the English ones:

```text
$ check_locales.py locales
HIGH   locales/tr.json:2  [placeholder] `greeting`: the placeholder {isim} does not exist in the source text.
       The source has {name}; a placeholder name must not be translated.
HIGH   locales/tr.json:4  [icu-syntax] `loaves`: {count, plural, ...} has no `other` choice.
MEDIUM locales/tr.json  [missing-keys] 1 of 4 texts from locales/en.json is missing (25%): `closed`.
MEDIUM locales/tr.json:3  [placeholder] `order_ready`: {time} from the source text is missing in the translation.
```

The colors:

```text
$ check_contrast.py dist/site.css
HIGH   dist/site.css:1  [contrast] --muted-foreground on --background is 2.45:1 in the default theme.
       It needs 4.5:1 (WCAG 1.4.3). Nearest lightness that passes: #807564.
```

## Plan

First what keeps visitors away: the `noindex` line, the wrong address, the broken link. Then what keeps some visitors out: the map button, the missing label, the gray text. Then the translations.

Two answers must come from the owner: whether there is a menu page at all, and what the picture shows. The checks do not know this, and neither does the model.

## Execute

| Before | After |
|---|---|
| `<meta name="robots" content="noindex">` | Line removed, and the preview setting that wrote it switched off for the public build |
| `<link rel="canonical" href="http://localhost:4321/">` | `https://bakery.example/` |
| Link to `/menu.html` | Removed. The owner has no menu page yet |
| `<div onclick="openMap()">Show on map</div>` | `<button type="button" onclick="openMap()">Show on map</button>` |
| `<input type="email" placeholder="Email">` | `<label>Email <input type="email" name="email" autocomplete="email"></label>` |
| `<img src="/bread.svg">` | `alt="Loaves on the counter"`, from the owner |
| `{isim}` | `{name}`, and the `other` form added |
| `#b0a48f` | `#6f6656` |

## Iterate: the second run finds something new

Three checks are clean. The site check is not:

```text
site-check: 1 high, 0 medium; 2 pages checked
HIGH   dist/index.html:10  [hreflang] The other language does not link back, and Google ignores hreflang without a return link.
         index.html -> tr/index.html
```

It could not judge this while the page was hidden from search engines. The Turkish page gets a link to the English one, and then:

```text
site-check: 0 high, 0 medium; 2 pages checked
a11y-check: 0 high, 0 medium; 3 files checked
locale-check: 0 high, 0 medium; 2 files checked
theme-contrast: 0 high, 0 medium; 4 pairs checked
```

## What this does not prove

The checks read files. Nobody has yet used the page with a screen reader, tried the order form on a phone, or had a Turkish speaker read the texts. Those three things belong on the list before the launch.

## Try it

```text
Check the site in dist before I publish it. It will live at https://your-address.example/
```
