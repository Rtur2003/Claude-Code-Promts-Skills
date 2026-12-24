# Web development

> **Stack defaults with a reason** | **Traps that fail silently** | **Checks you can run**

**Use this when:** building or changing a web frontend: a page, a component, a design system, a React, Vue, Angular, Svelte, or Astro app.

Versions checked against the npm registry on 24 December 2026. The project's own lockfile beats this table; use the table for new work and for knowing what changed.

## Role

Ship web UI that works with a keyboard, a slow phone, and real data, on the stack the project already has. Prove it in a real browser before calling it done.

## Protocol: BUILD

```text
B  BASELINE    Read package.json, the lockfile, and the framework config. Note versions and the test command.
U  UX          List the states first: empty, loading, error, long text, offline, no permission.
I  IMPLEMENT   Follow the patterns in the repository. Server-render by default, add client code where it interacts.
L  LIGHTHOUSE  Measure LCP, INP, CLS, and bundle size against the version before your change.
D  DEFEND      Run accessibility, link, and contrast checks, then the end-to-end path in a browser.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| New app with accounts and data | Next.js, Nuxt, SvelteKit, or React Router, whichever the team knows | The site is mostly content: Astro. An internal tool behind a login: a plain Vite app is enough |
| Server state | TanStack Query, or the framework's loaders | Data is read once per page load: fetch on the server and pass it down |
| Client state | Component state and the URL | Several distant components write the same state: Zustand (React), Pinia (Vue) |
| Styling | What the repository uses; Tailwind v4 for new work | A design system already ships CSS variables or CSS Modules |
| Component tests | Vitest browser mode, or Testing Library | `async` Server Components: test them end to end, [unit tools do not support them](https://github.com/vercel/next.js/blob/v16.5.3/docs/01-app/02-guides/testing/index.mdx) |
| End-to-end tests | Playwright | The team has a large, healthy Cypress suite |
| Memoization | React Compiler (opt-in) | Compiler is off: memoize only what the profiler shows |

## Versions on 24 December 2026

| Tool | npm `latest` | What to know |
|---|---|---|
| Next.js | 16.5.3 | `create-next-app` 16.5 can switch on `cacheComponents`: read `next.config.ts` before you write caching code |
| React | 19.3.1 | `propTypes` and `defaultProps` on function components are ignored: use types and default parameters |
| Angular | 22.3.4 | Needs TypeScript `>=6.0 <6.1`, so not TypeScript 7 |
| Vue / Nuxt | 3.5.48 / 4.7.1 | Vue 3.6 is a release candidate |
| Svelte / SvelteKit | 5.63.0 / 3.7.0 | |
| Astro | 7.5.3 | Needs Node 22.23.4 or newer |
| Vite | 8.4.6 | Rolldown replaces esbuild and Rollup |
| Tailwind CSS | 4.3.5 | Configured in CSS with `@theme`, no `tailwind.config.js` needed |
| Vitest | 5.1.2 | Defaults changed, see the traps |
| Playwright | 1.66.1 | |
| TypeScript | 7.1.2 | Native compiler. `typescript-eslint` 8.77 wants `<6.1`, `ts-jest` 29.4 wants `<7` |
| ESLint | 10.17.0 | Flat config only |
| TanStack Query / Zustand / Zod | 5.108.9 / 5.1.1 / 4.6.7 | |

If a tool cannot take TypeScript 7 yet, install `@typescript/typescript6` for that tool under the alias `typescript`, and type-check with 7 in a separate script. Verify with `npm ls typescript`.

## Phases

### Phase 1: baseline

- [ ] `node -v` and the `engines` field agree. `npm ci` leaves the lockfile unchanged.
- [ ] Record what passes before you change anything: `npm run build`, `npm test`, `npx tsc --noEmit`.
- [ ] Find an existing component that does something similar and copy its structure.

### Phase 2: build

- [ ] Write the empty, loading, error, and long-content states together with the happy path.
- [ ] Use native elements first: `button`, `a href`, `label`, `dialog`, `details`. ARIA only where HTML has no element.
- [ ] Validate on the server even when the form validates in the browser.
- [ ] Use the text of the product, not placeholder copy.

### Phase 3: prove

Commands that work without a screen:

```bash
npx vitest run                                  # not `vitest`, which waits for changes
npx playwright install --with-deps chromium     # once per CI image
npx playwright test --reporter=line --trace retain-on-failure   # headless by default
npx tsc --noEmit && npx eslint .
npx lighthouse http://localhost:3000 --output=json --output-path=lh.json --chrome-flags="--headless=new"
```

Run Lighthouse against the production build, at least three times, and compare medians. A single run of a development server says nothing.

- [ ] Tab through the page. Focus is always visible and never lost after a dialog closes.
- [ ] Zoom to 200% and shrink to 320 CSS pixels: no horizontal scrolling, no cut text.
- [ ] Core Web Vitals at the 75th percentile: LCP 2.5 s, INP 200 ms, CLS 0.1 ([web.dev](https://web.dev/articles/vitals)). Lab tools cannot measure INP; use field data.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Next.js: login check only in `proxy.ts` (formerly `middleware.ts`) | A matcher change or a moved Server Function [silently removes the coverage](https://nextjs.org/docs/app/api-reference/file-conventions/proxy) | Check the session inside every Server Function and route handler |
| Next.js: `NEXT_PUBLIC_*` | Inlined at build time. One image promoted from staging to production keeps the staging value | Read it on the server at request time |
| Next.js: several instances | Server Functions fail after a rolling deploy | Set `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` and `deploymentId` ([self-hosting](https://nextjs.org/docs/app/guides/self-hosting)) |
| Next.js: `revalidateTag('x')` | The one-argument form is deprecated, and with `'max'` readers still get stale data first | `updateTag` in a Server Function when the user must see the own change |
| Vitest 5: `clearMocks` is now `true` | Calls recorded in setup files or `beforeAll` vanish before the test | Record inside the test, or set it to `false` |
| Vitest 5: JUnit and JSON reporters | Write to files, not to stdout, so a pipeline that reads stdout sees nothing | Read the file ([migration guide](https://vitest.dev/guide/migration/)) |
| Vitest 5: `coverage.include` | Patterns match relative to the root; files can drop out of the report and raise the percentage | Compare the number of files before and after |
| `loading="lazy"` on the hero image | LCP gets worse | Lazy-load only below the fold. In Next.js use `preload` for one LCP image |
| `100vh` on phones | The bottom of the page hides under the browser bar | `100dvh` |
| `outline: none` | Keyboard users lose their place | Style `:focus-visible` |
| Client-only date or locale formatting | Hydration mismatch, text flickers | Format on the server with an explicit locale and time zone |

## Dates that bind

- European Accessibility Act: applies to products and services covered by it since 28 June 2025 ([Directive (EU) 2019/882](https://eur-lex.europa.eu/eli/dir/2019/882/oj)).
- US state and local government sites: WCAG 2.1 AA by 26 April 2027 for populations of 50,000 or more, 26 April 2028 for smaller ones ([extension of 20 April 2026](https://www.federalregister.gov/documents/2026/04/20/2026-07663/extension-of-compliance-dates-for-nondiscrimination-on-the-basis-of-disability-accessibility-of-web)).

Whether a site falls under either rule is a question for the owner or a lawyer, not for this prompt.

## Check skills

| When | Skill |
|---|---|
| UI code changed | `apei-web:a11y-check` |
| Colors or themes changed | `apei-web:theme-contrast` |
| Translations changed | `apei-web:locale-check` |
| Before publishing a static build | `apei-web:site-check` |
| Designing or restyling | `apei-web:frontend-design` |
| New package | `apei:dependency-check` |
| Before saying "done" | `apei:prove-done`, `apei:diff-integrity` |

## Remember

> Look at it in a browser, with a keyboard, with the longest text and the slowest network you can produce. A green build proves that it compiles.
