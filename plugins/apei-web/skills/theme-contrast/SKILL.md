---
name: theme-contrast
description: Measures the contrast of a theme's color tokens against WCAG 2.2 in light, dark, and every named theme, from CSS variables, Tailwind v4 @theme, shadcn/ui, and daisyUI. Use when picking or changing colors, adding dark mode, when text is hard to read, or when asked whether a palette passes AA.
argument-hint: "[folder or stylesheet | --pair <text color or token> <background>]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" *)
---

# Theme contrast

Contrast cannot be judged by looking at `oklch(0.556 0 0)`, and a theme that passes in light mode often fails in dark mode, where nobody looked. This script resolves the variables, works out every theme the stylesheet defines, and calculates the ratios.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" src/styles                          # all pairs it recognises
python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" app.css --pair brand background     # your own pair, needs 4.5
python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" app.css --pair brand background 3   # an icon, a border, large text
python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" --pair "#767676" white              # two colors, no file needed
python3 "${CLAUDE_SKILL_DIR}/scripts/check_contrast.py" app.css --list                      # every ratio, worst first
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. `--base main` limits the report to colors this branch changed, `--only` to the pairs you name. Exit code 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = a named pair could not be resolved, or there was no pair at all.

## What it reads

- Themes: `:root`, `@theme`, `.dark`, `[data-theme="..."]`, `prefers-color-scheme`, `@variant dark`, `light-dark()`, classes such as `.theme-rose`, and daisyUI's `@plugin "daisyui/theme"`.
- Colors: names, hex, `rgb`, `hsl`, `hwb`, `lab`, `lch`, `oklab`, `oklch`, `color(srgb | display-p3)`, `color-mix` in srgb, oklab, and oklch, bare shadcn channels such as `0 0% 100%`, and transparent colors over a known background.
- Pairs by name: `X-foreground` on `X`, `on-X` on `X`, `X-content` on `X`, `X-contrast` on `X-9`, `X-text` on `X-bg`, `text-*` on the page background, and any rule that sets `color` and `background` together.
- Tailwind classes: `bg-gray-100 text-gray-400` on one element or in a `cn()` or `cva()` string, with `dark:` and `hover:`, and a text color inside an element of the same file that paints the background. The names mean what your `@theme`, your variables, or the default palette say. A family that `tailwind.config` redefines is skipped.

## What each finding means

| Finding | Severity | Meaning |
|---|---|---|
| `contrast` below 3:1 | HIGH | Fails even for large text |
| `contrast` from 3:1 to 4.5:1 | MEDIUM | Allowed only from 24px, or 18.66px bold ([1.4.3](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)) |
| `contrast`, `--ring` below 3:1 | MEDIUM | The focus ring is hard to see ([1.4.11](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)) |
| `contrast` with "Nothing uses" | LOW | The token fails, but no file read here uses it |
| `contrast-rule` | HIGH or MEDIUM | One CSS rule sets both colors |
| `contrast-class` | HIGH or MEDIUM | Tailwind classes put the two together. The same pair is reported once, with a count. MEDIUM at most when one side is see-through |
| NOT CHECKED | | A variable comes from a script, a package, or an unknown background |

## How to act on it

1. The message gives the smallest change that passes, with the same hue and in the notation of your file, and the other side in brackets when that is reasonable. It is a starting point: a brand color that has to stay needs the other option.
2. Change the token, never one component. Then run it again: the same token sits in other pairs and in other themes.
3. In the dark theme use a lighter, less saturated version of the brand color. Do not reuse the light value.
4. If the brand color cannot change, use it for large text, borders, and shapes, and give body text a darker relative.
5. Look at the result in a browser, in both themes. Text over images and gradients, and colors set by a script, are not in the source.

## Traps

- The default neutral theme of shadcn/ui, as in its repository on 23 December 2026, has `--muted-foreground` on `--muted` at 4.33:1 and `--ring` on `--background` at 2.59:1 in light mode. Copying the default is not a pass.
- `destructive` in current shadcn/ui is used as a text color on the page as well as a button fill, so it has to pass on `--background` too.
- Ratios are not rounded up: 4.499:1 fails ([Understanding 1.4.3](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)). The script cuts after two decimals.
- WCAG excludes disabled controls and logos. Tokens named `disabled` are skipped, so do not use such a token for text people have to read.
- An input border below 3:1 is not automatically a failure. W3C's own example passes with 2.32:1, because the label inside shows where the field is ([Understanding 1.4.11](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)). It is not reported.
- `light-dark()` needs `color-scheme: light dark`; without it the light value is used in both ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/color_value/light-dark)).
- APCA is not part of WCAG 2.2. A palette tuned to APCA alone can fail a WCAG audit.

## Limits

- Pairs come from names. A color used in an unusual combination needs `--pair`.
- Classes are judged only where the file shows both colors. A component between the background and the text, a dynamic class, a gradient, an image, or a breakpoint (`md:`) ends the search in silence.
- The palette is read from `node_modules` when it is installed, else a copy of version 4.3.5 is used. Version 3 differs slightly.
- Colors in JavaScript theme objects or JSON tokens are not read. Export the CSS, or check the built stylesheet.
- Colors outside sRGB are clipped, so a value on a wide-gamut screen can differ slightly.

The color math is tested against the samples printed in CSS Color 4 and 5 and the ratios printed in W3C's Understanding pages.

Measured on 24 December 2026, on eight applications not used while writing the class rules (taxonomy, chatbot-ui, next-shadcn-dashboard-starter, open-webui, workout-cool, ai-chatbot, precedent, saas-starter; 683 pairs): 13 HIGH findings. We read all; one was a `|` between two buttons, which is now left out, and the other 12 are right. Reading Tailwind 3 classes such as `bg-opacity-20`, and keeping the tokens of `apps/web` away from `apps/mobile`, came after that run and are not in these numbers.

## Remember

> Measure every pair in every theme. A palette passes when the worst pair passes.
