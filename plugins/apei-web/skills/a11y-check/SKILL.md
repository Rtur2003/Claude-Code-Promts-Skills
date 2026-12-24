---
name: a11y-check
description: Finds accessibility mistakes that the source proves, in HTML, JSX, TSX, Vue, Svelte, Angular, and CSS. Use when asked whether a page or component is accessible, about WCAG, screen readers, keyboard use, alt text, aria-label or focus rings, after building UI, or before merging a front-end change.
argument-hint: "[folder or files | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_a11y.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_a11y.py" *)
---

# Accessibility check

Most accessibility failures in generated interfaces are ordinary: a button with only an icon, a `div` that reacts to a click, a field without a label. The source proves them, so no browser is needed. The script reports those and stays quiet where a spread, a component, or a run-time value may supply what is missing.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_a11y.py" src              # a folder or files
python3 "${CLAUDE_SKILL_DIR}/scripts/check_a11y.py" --base main      # only tags and rules this branch changed
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Tests and stories are left out unless you add `--include-tests`. Exit code 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = something could not be read, or nothing was there to check. Exit 2 is not a pass.

## What each finding means

| Rule | Severity | WCAG 2.2 | Fix |
|---|---|---|---|
| `img-alt`, `alt-text` | HIGH, MEDIUM for a file name as text | [1.1.1](https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html) | Say what the picture tells the reader. `alt=""` when it is decoration or the text next to it says the same |
| `click-no-keyboard`, `click-no-role` | HIGH, MEDIUM where the caller hands in `onClick` | [2.1.1](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html), [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | `<button type="button">` for an action, `<a href>` for a place |
| `control-name` | HIGH, MEDIUM for a `Button` component | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | Visible text, or `aria-label` on an icon button |
| `input-label`, `label-target` | HIGH in a page or when a label's `for` misses the field beside it, else MEDIUM | [3.3.2](https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html), [1.3.1](https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html) | A `<label>` whose `for` is the `id` of the field, or that wraps it |
| `label-in-name` | HIGH, MEDIUM for a component | [2.5.3](https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html) | Usually: delete the `aria-label` |
| `aria-role`, `aria-attribute` | HIGH, MEDIUM for a wrong value | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | Correct the name, or use the native element |
| `hidden-focusable` | HIGH, MEDIUM for a child | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | `inert` on the hidden region, or remove `aria-hidden` |
| `tabindex-positive` | MEDIUM | [2.4.3](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html) | `0`, and the right place in the source |
| `focus-outline` | HIGH for every element, else MEDIUM | [2.4.7](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html) | A `:focus-visible` style |
| `html-lang` | HIGH | [3.1.1](https://www.w3.org/WAI/WCAG22/Understanding/language-of-page.html) | The language of the content |
| `viewport-zoom` | HIGH | [1.4.4](https://www.w3.org/WAI/WCAG22/Understanding/resize-text.html) | Remove `user-scalable=no` and `maximum-scale` |
| `autoplay` | MEDIUM, LOW when muted | [1.4.2](https://www.w3.org/WAI/WCAG22/Understanding/audio-control.html), [2.2.2](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html) | Let people start and stop it |
| `nested-control` | HIGH, MEDIUM for components | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | One element, styled like the other; `asChild` where the library has it |
| `role-state` | HIGH, MEDIUM | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html) | The native element, or the state that the role needs |
| `table-header` | HIGH for a `<thead>` of `<td>`, else MEDIUM | [1.3.1](https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html) | `<th scope="col">` or `<th scope="row">` |
| `link-text` | MEDIUM when it stands alone, LOW in a sentence | [2.4.4](https://www.w3.org/WAI/WCAG22/Understanding/link-purpose-in-context.html) | The name of the target in the link |
| `paste-blocked` | HIGH | [3.3.8](https://www.w3.org/WAI/WCAG22/Understanding/accessible-authentication-minimum.html) | Remove the paste handler from password and code fields |
| `autocomplete` | MEDIUM | [1.3.5](https://www.w3.org/WAI/WCAG22/Understanding/identify-input-purpose.html) | A value from the HTML list, such as `given-name` |
| `page-title` | HIGH, whole pages only | [2.4.2](https://www.w3.org/WAI/WCAG22/Understanding/page-titled.html) | What the page is, then the site |
| `frame-title`, `list-structure`, `aria-reference`, `empty-heading` | MEDIUM | [4.1.2](https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html), [1.3.1](https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html) | A `title`; only `<li>` in a list; an `id` that exists; no empty heading |
| `timed-refresh`, `moving-text`, `change-navigates` | MEDIUM, HIGH for `<marquee>` | [2.2.1](https://www.w3.org/WAI/WCAG22/Understanding/timing-adjustable.html), [2.2.2](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html), [3.2.2](https://www.w3.org/WAI/WCAG22/Understanding/on-input.html) | Let people start, stop, and confirm it |
| `captions` | LOW | [1.2.2](https://www.w3.org/WAI/WCAG22/Understanding/captions-prerecorded.html) | A `<track kind="captions">` when someone speaks |
| `heading-jump` | LOW, whole pages only | [1.3.1](https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships.html) | Level by structure, size by CSS |

## How to act on it

1. **Fix the element before you add ARIA.** A native `button`, `a`, `label`, `dialog`, or `fieldset` brings role, name, focus, and keys. `role="button"` brings only the word. Add ARIA for what HTML cannot say.
2. **Change the smallest thing.** Do not wrap working markup, rename classes, or add handlers next to native ones: a `<button>` with an extra `onKeyDown` for Enter fires twice.
3. **Do not add `aria-label` to anything that has readable text.** It hides that text from voice control and is missed by translation.
4. **Run the functional tests again afterwards, and click through the changed parts.** In [a study of generated sites](https://arxiv.org/pdf/2611.29822), on 24 matched pairs, a broad accessibility skill raised the accessibility score from 88 to 92 and lowered functional correctness from 97.4 to 78.4. Turning a `div` into a `button` inside a form submits the form unless it has `type="button"`; a `button` inside a `button` or `a` is invalid and breaks clicks.
5. A finding that is wrong here gets a comment on the line or the line above: `apei-allow: reason`. Do not add ARIA to silence the script.

## What a script cannot see

- Contrast of real pixels, order and visibility on screen, focus after a dialog closes, live regions, zoom to 400 percent. Use the `theme-contrast` skill for color tokens, and axe in a browser test (`@axe-core/playwright`) for the rendered page. If the project has `eslint-plugin-jsx-a11y`, run that too.
- Four criteria that WCAG 2.2 added need the running page: focus hidden behind a sticky header (2.4.11), a way without dragging (2.5.7), targets of 24 by 24 pixels (2.5.8), and asking for the same data twice (3.3.7). Try them by hand.
- Whether an alt text or a label is true. Read them.
- Whether someone can finish the task. Go through it once with the keyboard alone, and once with VoiceOver, NVDA, or TalkBack.

No tool result is a statement of conformance. Say "these checks found nothing", not "this is accessible".

## Traps

- "Read more" under a heading fails 2.4.4: only text in the same sentence, paragraph, list item, or table cell counts as context, and a heading does not ([F63](https://www.w3.org/WAI/WCAG22/Techniques/failures/F63)).
- JSX inside `ImageResponse` (`opengraph-image.tsx`) becomes a PNG. `alt` and roles have no effect there, so such files are skipped. The text for that picture is `export const alt`.
- `<mat-icon>` hides its word from screen readers, so a Material icon button needs an `aria-label`. `matTooltip` gives a description, not a name.
- A placeholder gives a field a name in browsers, so axe accepts it. It disappears while typing, and [3.3.2](https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html) still asks for a label.
- A radio or checkbox with a `<label>` beside it is unlabelled until `for` and `id` match, or the label wraps it.
- `aria-hidden="true"` hides from screen readers only. The element still takes focus and clicks.
- In a text field the cursor shows the focus, so `outline: none` there is not reported ([Understanding 2.4.7](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html), examples).
- Tailwind v4 changed the meaning of `outline-none`: it removes the outline completely, also in forced-colors mode. The old behaviour is now `outline-hidden` ([upgrade guide](https://tailwindcss.com/docs/upgrade-guide), read 23 December 2026).
- iOS zooms into inputs with text below 16px. Raise the font size; do not block zoom.

## Limits

- Components are judged only where their name says what they are (`Button` with nothing but an icon). A label that a wrapper adds is respected, so mistakes inside wrappers are missed. An icon button directly in `<Tooltip title="...">` is not reported, because MUI and others turn that text into its name; antd and Bootstrap do not, so look at your own.
- `.astro`, `.erb`, `.php`, `.hbs`, MDX, and similar templates are listed as not read. Check the pages they produce.
- `focus-outline` looks for a replacement in the same file only.

Measured on 24 December 2026, with the rules as they are now except for the fixes named here, on nine projects that nobody had used before (AdGuard Home, dashy, it-tools, linkwarden, Ombi, overseerr, planka, stash, vikunja; 2,668 files): 212 HIGH findings. We read all: 191 are right and 21 were wrong, so about one in ten. Fourteen of the 21 had one cause, a tooltip component in planka that passes its text to the button as `aria-label`. The others were a translation directive that writes the text (2), a named handler that only stops the click (2), an `asChild` menu item, a focus reset with a ring for the controls below it, and a `div` that takes `onClick` as a prop and has a button for the same thing. All but the last are now quiet, and the last is MEDIUM, because the caller of such a component may have a button too. Each has a test, and the same projects give 191. Expect a similar share of wrong findings from a component library that we have not seen. MEDIUM findings were only sampled.

Earlier the same day, before the last rule changes: nine other projects (2,339 files) gave 25 HIGH, of which 11 were in test data, which is now left out, and one was in a block that is never shown. On 240 pages of seven published sites, `control-name`, `img-alt`, `frame-title`, and `page-title` agreed with axe-core 4.14 on every element. axe also reported `<li>` inside `role="menu"`, which this script does not.

## Remember

> Use the right element first, ARIA last, and run the tests again after every accessibility fix.
