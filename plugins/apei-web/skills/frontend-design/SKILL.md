---
name: frontend-design
description: Helps design and build interfaces that fit their content and brand instead of looking generated - type, color, spacing, real copy, every state, motion, dark mode. Use when building or restyling a page, component, dashboard, or landing page, or when a UI looks generic, bland, or AI-made.
argument-hint: "[what to design]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/design_inventory.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/design_inventory.py" *)
---

# Front-end design

An interface looks generated when its choices could belong to any product: the same hero, the same three cards, the same accent color, and text that says nothing. The cure is not decoration. Decide from the content and from what the project already has, finish the parts that are usually left out, and check the result with something other than your own opinion.

**Skip this skill** for a copy fix or a bug in existing styles. In a project whose design is settled, do steps 1, 4, and 7 only.

## 1. Take stock

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/design_inventory.py" .    # from the root, so that shared packages are read too
```

It prints the color tokens with their dark values, type sizes, fonts, spacing steps, corners, shadows, and shared components, each with how often it is used. On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Then:

- **Look at two or three real screens** and the logo. An existing system wins over your taste. If you have to break it, say where and why.
- **Get the real content.** Names, numbers, prices, the longest title, the emptiest account. If there is none, write plausible content for this product and mark it as invented. Never fill in testimonials, customer logos, or statistics as if they were real.
- **Say in one sentence** who opens this screen, on which device, and what they want to have done a minute later. Everything on the screen serves that sentence or goes.
- Ask only what changes the result: brand limits, light or dark, languages. Decide the rest and say so.

## 2. Write the decision sheet

Seven lines before any code, each with a value and a reason. "Clean and modern" is not a value.

| Decision | Take it from the project | If the project has nothing | Checked by |
|---|---|---|---|
| Structure | The pattern of the nearest existing screen | The plainest form that fits: a table, a list, a form, a page of text. Cards only for things people compare, move, or open | The sentence from step 1: is its answer visible without scrolling at 360px? |
| Density | The spacing step used most between rows | Used all day: rows of 32 to 40px. Read once: more room | Screenshot with real data |
| Type | The sizes at the top of the inventory | Body 16px, lines of 45 to 75 characters, at most five sizes. One family; a second needs a job. `tabular-nums` in columns | `new-size`, `new-font` |
| Color | Tokens by role: page, surface, text, muted text, border, action, danger | Those seven roles as custom properties with a dark value each. One color means "you can act here" | `raw-color`, `theme-contrast` |
| Space | The three or four steps that make up most of the count | 4, 8, 16, 24, 48px. The gap between groups is at least twice the gap inside them | `new-space` |
| Edges | The usual corner and shadow | One way to separate surfaces (line, tone, or shadow), one radius for each size of thing | `new-corner`, `new-shadow` |
| One thing to remember | What only this product has: its data, a photograph, a way of working | One idea. The rest stays quiet | Cover the logo: could a competitor use this page? |

The third column holds our starting values, not rules. A brand guide or a good reason beats them.

## 3. Reject your own defaults

Models return to the same few looks. An instruction such as "make it unique" only swaps one default for another, so name the patterns and reject them, unless the brand really has them ([Anthropic's notes for Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5) give the same advice). [references/generated-look.md](references/generated-look.md) lists the common signs, each with what to do instead. Read it before the first layout.

## 4. Build every state

A screen is finished when these exist, with real wording:

| State | What it needs |
|---|---|
| Empty | What will be here, and the first step. Different texts for "nothing yet" and "nothing found" |
| Loading | The space is kept, so nothing jumps. Nothing at all when it takes under about a third of a second |
| Error | What happened, whether anything was lost, what to do now. The input stays in the form |
| Partial and slow | Some data is there, some is not. A saved change shows as saved |
| Too much | A name of 60 characters, 10,000 rows, a German label, a price in a long currency |
| No permission, offline | Say it, do not hide the button without a word |
| Hover, focus, active, disabled | Focus is always visible. A disabled control says why near it |

Make each state reachable without breaking the backend, by a story, a prop, or a query parameter in development, or nobody will look at it.

Then the frame: 320px wide, 200 percent zoom, dark theme, right-to-left (use `margin-inline`, `text-align: start`), and touch without hover.

## 5. Write the words

Buttons say what happens: "Send invoice", not "Submit". Headings say what the section contains. No slogans inside a tool. If you cannot write the text, the design is not understood yet.

## 6. Motion and platform

Motion explains a change: where something came from, what moved. Roughly 100 to 300 ms, `transform` and `opacity` only, inside `@media (prefers-reduced-motion: no-preference)`. No entrance animation for text that people came to read.

Dialogs, popovers, tooltips, growing text fields, and page transitions no longer need a library in current browsers. Several of these changed in 2026, after most training data. Read [references/platform-2026.md](references/platform-2026.md) before you add a package or a polyfill for one of them, and before you write Tailwind v4 classes.

## 7. Check it

1. **What did you add?** `python3 "${CLAUDE_SKILL_DIR}/scripts/design_inventory.py" . --base main` lists colors written as values where a token exists, and sizes, steps, corners, shadows, and fonts that the project did not have. Each one is in your decision sheet, or it goes.
2. **Screenshots at three widths, light and dark.** Use the project's own browser tests or your browser tool. With Playwright installed:

   ```bash
   for w in 360 768 1440; do for c in light dark; do
     npx playwright screenshot --viewport-size="$w,900" --color-scheme=$c --full-page http://localhost:3000/page "shot-$w-$c.png"
   done; done
   ```

   `--color-scheme` changes only what `prefers-color-scheme` sees. Where a class or a switch sets the theme, set that. Open the pictures: is the first thing you see the first line of your sheet? Then remove one thing. Take the empty, the error, and the "too much" state as well.
3. **At 360px, in the browser console:** the first line has to be `false`, the second lists controls below 24 by 24 pixels (WCAG 2.5.8; links inside a sentence are exempt).

   ```js
   document.documentElement.scrollWidth > document.documentElement.clientWidth
   [...document.querySelectorAll("a, button, input, select, [role=button]")].filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.width < 24 || r.height < 24); })
   ```
4. **Keyboard only.** Do the main task with Tab, Shift+Tab, Enter, Space, arrows, and Esc. Write down where focus was invisible, jumped, was trapped, or was lost after a dialog closed.
5. **The other checks:** `theme-contrast` for the colors, `a11y-check` for the markup, `locale-check` with more than one language, `site-check` on the finished build of a website.
6. **The project's tests.** A restyle must not change behaviour.

If there is no browser, say "nobody has looked at this yet". You cannot judge a layout from its code.

Hand over with the decision sheet, the states that exist, the widths and themes that were looked at, and every invented text or number that has to be replaced.

## Measured

**The effect on finished pages is not measured.** Nobody has compared pages made with and without this skill, so judge it by your own screenshots. Only the inventory script has numbers: on 24 December 2026 we ran `--base` on 185 commits of six public projects that touch markup or styles (umami, hedgedoc, karakeep, homepage, miniflux, healthchecks). It gave 14 LOW notes and no MEDIUM. All 14 name a value that was new there; whether each was wanted, only the authors know. `new-font` was widened after that run and is not measured.

## Limits

The script reads CSS custom properties, declarations, and Tailwind classes. It does not read theme objects in JavaScript (MUI, Chakra), CSS-in-JS templates, or `tailwind.config`, and it does not know which of two colors is the better one. With `--base`, a size, step, corner, or shadow counts as new only when the project had at least ten uses of that kind before; in a young project, silence says nothing.

For more taste and less checking, look at [impeccable](https://github.com/pbakaus/impeccable), which has its own rules engine and commands for one aspect at a time, or [taste-skill](https://github.com/Leonxlnx/taste-skill). We have not compared the results. For a brand identity, illustration, or research with users, say that a person has to do it.

## Remember

> Take stock, decide with values, finish the states, and look at the result in a browser.
