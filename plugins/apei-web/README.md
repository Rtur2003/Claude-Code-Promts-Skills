# apei-web

Checks for web front ends, and a guide for designing them. The checks are Python scripts that read your files: no install step, no network, nothing of your project is executed.

```text
/plugin install apei-web --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`a11y-check`](skills/a11y-check/SKILL.md) | Accessibility mistakes that the source proves, in HTML, JSX, TSX, Vue, Svelte, Angular templates, and CSS, each with its WCAG criterion |
| [`theme-contrast`](skills/theme-contrast/SKILL.md) | Contrast of color tokens in light, dark, and named themes: CSS variables, Tailwind v4, shadcn/ui, daisyUI. Also for two colors that you type in, and with the nearest color that passes |
| [`locale-check`](skills/locale-check/SKILL.md) | Missing keys, broken placeholders, ICU messages, and plural forms in JSON, TypeScript, ARB, Android, iOS, gettext, XLIFF, .NET, Java, Laravel, and Rails files |
| [`site-check`](skills/site-check/SKILL.md) | A built static site before it goes live: links, titles, canonical, hreflang, `noindex`, sitemap, structured data, link previews, unfilled values |
| [`frontend-design`](skills/frontend-design/SKILL.md) | Designing a page or component from its content and the project's own tokens, with every state and a check at the end. Its script lists the colors, sizes, and steps in use, and what a branch adds to them |

Claude loads the skill that fits when you ask, for example, "do our colors pass AA in dark mode?" or "we go live tomorrow, is anything broken?".

## What a result looks like

From one small sample component and its English and Polish texts; long lines are cut at `...`:

```text
a11y-check: 4 high, 0 medium; 1 file checked
HIGH   src/Card.tsx:6  [click-no-keyboard] This <div> reacts to a click but not to the keyboard, and nothing tells a screen reader ...
HIGH   src/Card.tsx:7  [img-alt] This <img> has no alt attribute, so a screen reader reads the file name or nothing. ...
HIGH   src/Card.tsx:8  [label-in-name] The aria-label replaces the visible text and does not contain it, ...
         visible: Pay now / aria-label: Submit form
HIGH   src/Card.tsx:9  [control-name] This button has no text and no label, so a screen reader announces only "button". ...

theme-contrast: 1 high, 0 medium; 1 pair checked
HIGH   src/Card.tsx:10  [contrast-class] text-gray-400 inside an element with bg-white is 2.60:1. ... Passes with text-gray-500.
         #99a1af on #ffffff

locale-check: 1 high, 1 medium, 1 low; 2 files checked
HIGH   locales/pl.json:2  [placeholder] `greeting`: the placeholder {{imie}} does not exist in the source text, ...
         Cześć {{imie}}
MEDIUM locales/pl.json:3  [plural-forms] 1 plural text in pl has no form for few, many: `files`. ...
LOW    locales/pl.json  [missing-keys] 1 of 3 texts from locales/en.json is missing (33%): `save`. ...
```

Exit code 0 means nothing blocking was found, 1 means a HIGH finding, and 2 means that something could not be checked, which is never a pass. For CI, `--format github` writes annotations and `--format sarif` a report. `a11y-check`, `theme-contrast`, `locale-check`, and the design inventory take `--base main` to report only what a branch changed.

## What it does not do

A script cannot say that a page is accessible, that a translation reads well, or that a design is good. Each skill names the tool or the person for the rest: axe and a screen reader, a native speaker, a browser with your own eyes in front of it.

Requires Python 3.10 or newer. License: [MIT](LICENSE).
