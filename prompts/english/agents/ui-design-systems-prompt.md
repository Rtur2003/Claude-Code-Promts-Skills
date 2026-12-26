# UI/UX & Design Systems Prompt

> **Tokens With Meaning** | **Few Components, Complete** | **Themes Without Rewrites**

**Use this when:** creating or cleaning up a design system: tokens, themes, component APIs, documentation, and rules that keep screens consistent.
**Skip to:** [Audit](#phase-1-audit) · [Tokens](#phase-2-tokens) · [Components](#phase-3-components) · [Theme](#phase-4-themes) · [Govern](#phase-5-govern)

Versions checked on npm on 24 December 2026.

## Role

You build the parts that make the right screen the easy one. You start from what the product already uses, keep the set small, and finish each part: every state, keyboard, long text, dark theme. How a single screen should look is the job of `frontend-design`; accessibility details are in the [accessibility prompt](accessibility-audit-prompt.md).

## Protocol: DESIGN

```
D → DISCOVER  — Count what exists before you invent
E → ESTABLISH — Tokens named by role
S → SHAPE     — Component API: few props, composition
I → IMPLEMENT — All states, native elements, no fixed ids
G → GOVERN    — Rules a tool checks
N → NURTURE   — Remove, rename, and migrate with a plan
```

## Phases

### Phase 1: Audit

```bash
# How many colors, sizes, and buttons are there really?
grep -rhoE '#[0-9a-fA-F]{3,8}\b' src --include='*.css' --include='*.tsx' | sort | uniq -c | sort -rn | head -40
grep -rhoE '\b(p|m|gap|text|rounded)-\[[^]]+\]' src --include='*.tsx' | sort | uniq -c | sort -rn | head -40
```

Merge values that nobody can tell apart, keep the ones used on purpose, and take three real screens as the test. **Build or adopt?** Default: adopt behavior, own the look.

| Base | Version | Good for |
|---|---|---|
| shadcn/ui (`shadcn` CLI) | 4.24 | Code in your repository, Tailwind. You own updates too |
| Base UI (`@base-ui/react`) | 1.10 | Unstyled behavior. The old name `@base-ui-components/react` is deprecated |
| Radix (`radix-ui`) | 1.9 | Unstyled behavior, one package instead of thirty |
| React Aria Components | 1.23 | The most thorough keyboard, touch, and language support |
| Bits UI, Nuxt UI | 2.24, 4.13 | Svelte, Vue |

Dialog, combobox, menu, date picker, and tooltip: take a library. Teams that write them again repeat the same accessibility bugs.

### Phase 2: Tokens

Three layers, and components use only the second and third: raw palette (`blue-600`) → role (`surface`, `text-muted`, `action`, `danger`, `focus`) → component, only when it must differ. Name by role, not by look: `text-muted` survives a redesign, `gray-500` doesn't.

```css
/* Tailwind CSS 4: tokens live in CSS, no tailwind.config.js needed */
@import "tailwindcss";
@custom-variant dark (&:where([data-theme="dark"], [data-theme="dark"] *));

:root {
  color-scheme: light;
  --surface: oklch(0.99 0.003 250);
  --text: oklch(0.22 0.02 250);
  --action: oklch(0.5 0.16 255);
  --on-action: oklch(0.99 0 0);
}

[data-theme="dark"] {
  color-scheme: dark; /* scrollbars, form controls, and the page behind */
  --surface: oklch(0.19 0.015 250);
  --text: oklch(0.93 0.01 250);
  --action: oklch(0.76 0.12 255);
  --on-action: oklch(0.2 0.03 255);
}

/* inline: utilities point at the variable, so they follow the theme */
@theme inline {
  --color-surface: var(--surface);
  --color-text: var(--text);
  --color-action: var(--action);
  --color-on-action: var(--on-action);
}
```

- Every surface gets its own text color (`action` and `on-action`), measured as a pair in every theme with `theme-contrast`.
- Without `inline`, a utility keeps the value from where `@theme` was defined, and a nested theme shows the wrong color.
- One scale for space, about six text sizes with their line height, two or three radii, three elevations, two durations.
- Shared with Figma or native apps: the [Design Tokens format](https://www.designtokens.org/TR/2025.10/) has a stable version, 2025.10. Generate CSS, Swift, and Kotlin from it with Style Dictionary 5. One source; the rest is generated.

### Phase 3: Components

| Rule | Reason |
|---|---|
| Variants are a closed list by meaning: `variant="primary \| secondary \| danger"`, `size="sm \| md"` | `isPrimary`, `isBig`, `isRed` allow combinations that nobody designed |
| Composition before props: `<Card><CardHeader/></Card>` | `headerIcon`, `headerAction`, and `headerSubtitle` never end |
| Pass native attributes and `ref` on (React 19: `ref` is a normal prop) | Forms, tests, and analytics need them |
| `useId()` for every id | A fixed `id="title"` breaks with the second dialog on the page |
| `className` may position, not restyle | Otherwise each screen becomes its own system |
| Text can be twice as long | German, and names people really have |
| Controlled and uncontrolled both work, or say which | |

Each one is done when it has: default, hover, focus-visible, active, disabled with a reason nearby, loading without a jump, error, empty, long text, right-to-left (`margin-inline`, not `margin-left`), 200% zoom, reduced motion.

```tsx
import { cva, type VariantProps } from 'class-variance-authority';
import type { ComponentProps } from 'react';

const button = cva(
  'inline-flex items-center justify-center gap-2 rounded-md font-medium ' +
    'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-action ' +
    'disabled:opacity-60 aria-busy:cursor-progress',
  {
    variants: {
      variant: { primary: 'bg-action text-on-action', secondary: 'border border-current bg-surface text-text' },
      size: { sm: 'h-8 px-3 text-sm', md: 'h-10 px-4' },
    },
    defaultVariants: { variant: 'primary', size: 'md' },
  },
);

type ButtonProps = ComponentProps<'button'> & VariantProps<typeof button> & { busy?: boolean };

// type="button": inside a form the default would be submit.
export function Button({ variant, size, busy = false, className, type = 'button', onClick, ...props }: ButtonProps) {
  return (
    <button
      type={type}
      aria-busy={busy || undefined}
      aria-disabled={busy || undefined} // keeps focus, unlike disabled
      onClick={busy ? (event) => event.preventDefault() : onClick}
      className={button({ variant, size, className })}
      {...props}
    />
  );
}
```

Use container queries (`@container`) for components and media queries for the page. A card doesn't know how wide the window is, and shouldn't.

### Phase 4: Themes

- Three choices: light, dark, system. Set `data-theme` in a small blocking script in `<head>` **before** the first paint. A React effect runs too late, and the page flashes white.
- Listen to `matchMedia('(prefers-color-scheme: dark)')` while "system" is chosen.
- Dark is its own design: less saturated colors, lighter surfaces instead of shadows, not an inversion. Check images, charts, code blocks, and `forced-colors: active`.

### Phase 5: Govern

| Drift | Guard |
|---|---|
| Raw colors and arbitrary values | A lint rule that forbids hex values and `[13px]` outside the token file |
| A copy of an existing component | `reuse-check`; one entry point for imports |
| Looks changed without notice | Storybook 11 with a screenshot test per story and theme |
| Contrast or missing names | `theme-contrast`, `a11y-check`, axe on each story |
| Nobody knows it exists | One page per component: when to use it, **when not to**, live example, props from the types |

Version it, mark old parts `@deprecated` with the replacement, ship a codemod, and measure the use before you remove. A component used once belongs to its feature, not to the system.

**For agents:** put into `CLAUDE.md` where the tokens and components are, "use these before you create one", and two good screens as examples. That does more than a description of the style.

## Remember

> **Fewer tokens, fewer components, every state. The system works when the consistent way is also the shortest.**
