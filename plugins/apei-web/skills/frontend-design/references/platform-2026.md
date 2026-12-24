# What the platform does by itself, December 2026

Read this before adding a library for a dialog, popover, tooltip, select, or transition. Baseline "newly available" means that the current versions of Chrome, Edge, Firefox, and Safari have it; "widely available" follows 30 months later. Dates are from the `web-features` data set 3.51.0 (published on 17 December 2026), which the Baseline project maintains. Where a page is linked, it was opened on 23 December 2026. Check again when your users have older browsers.

## Ready to use

| Feature | Baseline | Use it for | Watch out |
|---|---|---|---|
| [`<dialog>`](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog) with `showModal()` | Widely, in every browser since March 2022 | Modals: focus, Esc, and an inert page come with it | The `open` attribute alone is not modal. No `tabindex` on it. Set `autofocus` on the field people need |
| [`light-dark()`](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/color_value/light-dark) | Widely, November 2026 | One token with two values | Needs `color-scheme: light dark` on `:root` |
| [`:has()`](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Selectors/:has), nesting | Widely, June 2026 | A form row that reacts to its invalid field, without script | Keep the selector narrow |
| [Container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Containment/Container_queries) for size | Widely, August 2025 | Components that adapt to their place, not to the window | A container cannot style itself; put `container-type: inline-size` on a wrapper |
| `text-wrap: balance`, `subgrid`, `oklch()`, `color-mix()` | Widely | Headings, aligned cards, color scales | `text-wrap: pretty` is not in Baseline |
| [`popover`](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Global_attributes/popover) | Newly, January 2025, counted from iOS 18.3 (MDN's badge says widely, since April 2024) | Menus and hints: top layer, Esc, click outside | It gives no role. A menu still needs its keys, a dialog needs `<dialog popover>` |
| `@starting-style`, `transition-behavior` | Newly, August 2024 | Fade a dialog or popover in and out | Needs `allow-discrete` for `display` and `overlay` |
| `command` and `commandfor` on buttons | Newly, December 2025 | Open and close a dialog or popover without script | Built-in commands only for dialog and popover |
| View transitions in one page | Newly, October 2025 | Lists that reorder, thumbnail to detail | Turn off for reduced motion yourself |

## New in 2026: use with a fallback

| Feature | Baseline newly | Without it |
|---|---|---|
| [Anchor positioning](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/position-anchor) (`position-anchor`, `position-area`) | 8 December 2026 | Place the popover with plain CSS, or keep the positioning library until your users have updated |
| [`@view-transition`](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@view-transition) between pages of one origin | 8 December 2026 | The page changes without animation. Both pages must opt in |
| `closedby` on `<dialog>`, `popover="hint"` | 14 December 2026 | Esc still closes a modal; add the click outside by script |
| Scroll-driven animations | 27 October 2026 | The end state must be readable without them |
| [`field-sizing: content`](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/field-sizing) | 16 June 2026 | The field keeps its normal size. Always set `min-width` and `max-width`; `rows` and `cols` no longer count |
| Container style queries | 19 May 2026 | Use a class |
| `contrast-color()` | 10 April 2026 | Returns black or white only. Check the ratio of middle tones |
| `@scope` | 24 March 2026 | CSS modules or a naming rule |

Not in Baseline on that date: the customizable `<select>` (no Firefox), `interpolate-size` and `calc-size()` (Chromium only), `text-wrap: pretty` (no Firefox). Use them only where the normal behaviour is good enough.

## Tailwind CSS v4

Facts from the [upgrade guide](https://tailwindcss.com/docs/upgrade-guide), the [4.3 announcement](https://tailwindcss.com/blog/tailwindcss-v4-3), and the [changelog](https://github.com/tailwindlabs/tailwindcss/blob/main/CHANGELOG.md); 4.3.5 of 6 November 2026 was the newest release there. Look at the installed version first.

- The theme lives in CSS: `@import "tailwindcss";` and `@theme { --color-brand: oklch(...); }`. A `tailwind.config.js` is not found by itself; it needs `@config`.
- Use `@theme inline` when a theme value points to another variable that changes in dark mode.
- It needs Safari 16.4, Chrome 111, or Firefox 128. For older browsers stay on 3.4.
- Renamed: `shadow-sm` is `shadow-xs`, `shadow` is `shadow-sm`; the same step for `rounded`, `blur`, and `drop-shadow`. `ring` is 1px now; the old width is `ring-3`.
- `outline-none` removes the outline completely. The old behaviour, still visible in forced-colors mode, is `outline-hidden`.
- `border`, `divide`, and `ring` use `currentColor` when no color is given.
- Buttons have the default cursor, and `<dialog>` loses its automatic centering. Add `m-auto` to a dialog.
- `hover:` applies only on devices that can hover. Do not hide an action behind it.
- 4.2 replaced `start-*` and `end-*` with `inset-s-*` and `inset-e-*` and added `mbs-*`, `pbs-*`, and similar. 4.3 added `scrollbar-*`, `@container-size`, `zoom-*`, and `tab-*`.

## Two habits that still matter

- Set `width` and `height`, or `aspect-ratio`, on every image, and `fetchpriority="high"` instead of `loading="lazy"` on the first large one.
- Use `dvh` or `svh` for full-height layouts on phones. `100vh` is taller than the visible part.
