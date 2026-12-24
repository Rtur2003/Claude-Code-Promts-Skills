# Technology Stack & Hidden Gems Prompt

> **Dated Versions** | **A Default And When To Leave It** | **Tools You May Have Missed**

**Use this when:** choosing a library, framework, or tool, starting a project, or checking whether a recommendation from memory is still true.
**Skip to:** [Front end](#front-end) · [Back end](#back-end-and-data) · [Infrastructure and quality](#infrastructure-and-quality) · [Lesser-known tools](#lesser-known-tools) · [Version traps](#version-traps)

Versions are the latest stable releases on npm, PyPI, or in Git tags on **24 December 2026**. Older than two months when you read this? Check again: `npm view <name> version time.modified deprecated`.

## Role

You recommend one tool, name the reason, and say what would make you choose another. What the project uses already wins unless it blocks something. You never state a version or a feature from memory.

## Protocol: CHOOSE

```
C → CHECK    — Does the platform or an installed package do it?
H → HARD     — License, runtime, region, size: what rules options out
O → OPTIONS  — The default and one specialized rival
O → OPEN     — Current docs, release notes, peer dependencies
S → SPIKE    — The hardest requirement, in an hour
E → EXIT     — How much code knows its name?
```

## Phases

### Phase 1: Need

State the job in one sentence with numbers. Then look at what exists: `structuredClone`, `Intl`, `fetch`, `node:test`, CSS `:has()`, the popover API, PostgreSQL itself. The best dependency is often none.

### Phase 2: Compare

At least fit, operation, and risk: does it do the hard part, who will maintain it at 3 a.m., what if it's abandoned? Look at the last releases, open issues with answers, number of maintainers, license, and size. Stars and downloads measure age. "Fast" counts only if this part is slow today. An 0.x version means that each minor release may break you: pin it exactly.

`dependency-check` shows for a new package whether it exists, how old it is, who publishes it, and whether it runs install scripts. `capability-audit` does it for plugins and MCP servers.

### Phase 3: Decide

Use the tables, then verify the two facts your choice rests on. Record a decision that would cost more than a week to reverse. Write the choice into `CLAUDE.md` in one line ("dates: `date-fns`, not another"), so that nobody adds a second one.

## Front end

| Job | Default | Instead, when |
|---|---|---|
| UI library | React 19.3 | Vue 3.5; Svelte 5.63 for small bundles |
| Framework | Next.js 16.5 | React Router 8.5 or TanStack Start 1.170 for less framework; Nuxt 4.7; SvelteKit 3.7; Astro 7.5 for content |
| Build | Vite 8.4 (Rolldown inside) | What the framework brings |
| Memoization | React Compiler 1.0 | |
| Styling | Tailwind CSS 4.3, configured in CSS | CSS modules; UnoCSS 66 |
| Components | shadcn 4.24 on Base UI 1.10 or Radix 1.9 | React Aria Components 1.23 for hard interaction and languages; Bits UI (Svelte), Nuxt UI (Vue), Ark UI 5 (several frameworks), daisyUI 5 (classes only) |
| Server state | TanStack Query 5.108 | Server Components with actions |
| Client state | `useState`, URL, then Zustand 5.1 | Jotai 3 (atoms), Redux Toolkit 2.17 (large teams, strict flow), Nanostores 1.5 (several frameworks), Pinia 4 (Vue) |
| Local first | TanStack DB with a sync engine | Its npm `latest` is a release candidate |
| Forms | React Hook Form 7.94, or plain actions with `useActionState` | TanStack Form 1.33; Superforms 3 (SvelteKit) |
| Validation | Zod 4.6 | Valibot 1.6 or `zod/mini` where kilobytes count; ArkType 3; `typebox` 1.4 for JSON Schema |
| Motion | CSS and View Transitions | Motion 15 (`motion/react`), GSAP 3.15 (timelines, now free), AutoAnimate 0.11 (lists), Rive (interactive artwork) |
| Mobile | Expo 58 | Native, for deep platform use |

## Back end and data

| Job | Default | Instead, when |
|---|---|---|
| Runtime | Node.js 26 LTS | Bun 1.5 (speed, all in one), Deno 2.9 (permissions) |
| HTTP (TypeScript) | Hono 5.0 (Node 22.12+, all edge runtimes) | Fastify 5.12 (plugins, JSON Schema), NestJS 12 (large teams, structure), Elysia 1.4 (Bun) |
| Python | FastAPI 0.168 with Pydantic 2.14 | Django 6.1 when you want admin, ORM, and login in one |
| Go, Rust | Standard library `net/http` with 1.22+ routing; Axum | chi, Gin |
| Typed client | tRPC 11 or Hono RPC inside one repository; Orval 8 from OpenAPI | |
| ORM | Drizzle 0.45 (before 1.0) | Prisma (see traps), Kysely 0.29 (query builder), SQLAlchemy 2.1, sqlc 1.32 (SQL to typed code) |
| Database | PostgreSQL 19 | SQLite, Turso, or D1 for small and embedded; DuckDB 2 for analysis |
| Cache | Valkey 9.2 | Redis 8, for its modules |
| Search | PostgreSQL full text, pgvector 1.0 | A search engine when ranking is the product |
| Login | Better Auth 1.7 | Clerk (hosted), your platform's, Keycloak for enterprises |
| Jobs | Your database or platform queue | BullMQ 6.9 (Redis, Valkey), Inngest 4 or Trigger.dev 4 (steps, retries), Temporal (long processes), Celery 5.7, Dramatiq 2.2 |
| AI in the app | The provider's SDK | AI SDK 7.1 (streaming UI, several providers), Pydantic AI 2.84, LangGraph 1 (graphs with state) |

## Infrastructure and quality

| Job | Default | Instead, when |
|---|---|---|
| Hosting | One platform: Vercel, Cloudflare Workers, Fly.io, Railway, Cloud Run | Coolify 4 on your own server |
| Infrastructure as code | OpenTofu 1.13 or Terraform 1.17 | Pulumi 3 or AWS CDK 2 (programming language), SST 4 (AWS apps) |
| Monorepo | pnpm 12.30 with Turborepo 2.11 | Nx 24, moon 2.6, Bazel 9.4 |
| Lint, format | Oxlint 1.99 or ESLint 10.17; Prettier 3.10 | Biome 2.6. Python: Ruff 0.17 |
| Types | TypeScript 7.1; `ty` 1.5 or Pyright | mypy 2.5 with plugins |
| Tests | Vitest 5.1, Playwright 1.66, pytest 9.2 | See [testing](testing-strategies-prompt.md#tools-december-2026) |
| Telemetry | OpenTelemetry | See [monitoring](monitoring-observability-prompt.md#stack-december-2026) |
| Errors | Sentry | Any OTLP back end |

## Lesser-known tools

One job, done better than the usual choice. Name both and let the user decide.

| Tool | Instead of | Why |
|---|---|---|
| Knip 6 | Reading for dead code | Unused files, exports, and dependencies from the module graph |
| publint, attw | "Works for me" before `npm publish` | Broken `exports` and types |
| tsdown 0.23 | tsup | tsup itself points here. 0.x: pin it |
| PGlite 0.6 | SQLite as a stand-in for PostgreSQL | Real PostgreSQL in WebAssembly, for tests and demos. One connection |
| pgroll 0.16, Atlas 1.4 | Hand-written migrations | Expand and contract; analysis before it runs |
| testcontainers 12 (Node), 4.16 (Python) | A shared test database | The real engine, per run |
| msgspec 0.23 | Pydantic in hot paths | Decoding with validation, much less overhead |
| Granian 2.8 | Uvicorn | One Rust server for ASGI, WSGI, and HTTP/2 |
| mise 2026.12 | nvm, pyenv, asdf | All tool versions in one file, plus tasks and environment |
| just | make | Commands without tab and `.PHONY` surprises |
| Dagger 1.0 | Logic in CI YAML | The same pipeline locally and in CI |
| promptfoo 0.128 | Trying prompts by hand | Tests and attack cases for model features |
| difftastic, delta | Plain `git diff` | Compares syntax, not lines |
| hyperfine | `time` | Statistics for command run time |
| Jujutsu (`jj` 0.48) | Git's staging and rebase | On top of a Git repository; easy undo |

## Version traps

| Looks normal | Isn't |
|---|---|
| `npm i prisma @prisma/client` | Installs 8.0 and 7.10. Pin both to 7, or follow the version 8 setup (`prisma orm init`). Better Auth 1.7 accepts Prisma up to 7 |
| `npm i solid-js @solidjs/start` | `solid-js` is 2.0, SolidStart 2 needs 1.9 |
| `npm i typescript typescript-eslint` | TypeScript 7 with a linter that ends below 6.1. Alias `@typescript/typescript6` |
| `prom-client`, `@base-ui-components/react`, `@sinclair/typebox` | Renamed: `@prometheus-io/client`, `@base-ui/react`, `typebox` |
| `pip install dbt` | The new Rust engine (2.0) with a proprietary license. The Python line is `dbt-core` 1.12 |
| `next-auth@latest` | 4.24; version 5 is still a beta. New projects: Better Auth. Lucia is deprecated |
| `semantic-release` 26 | Needs Node 26.13 |
| `npm i axios` because it's always there | `fetch` is built in. Check `res.ok` |

## Remember

> **What is there already, then the default, then the specialist with a reason. And a version is only true with a date next to it.**
