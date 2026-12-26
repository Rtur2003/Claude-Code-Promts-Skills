# Full-Stack Rapid Development Prompt

> **One Vertical Slice** | **Types From Database To Screen** | **Boring Where It Counts**

**Use this when:** starting a web application, choosing its stack, or adding a feature that goes from the table to the page.
**Skip to:** [Choose the stack](#phase-1-choose) · [First slice](#phase-2-one-slice) · [Patterns](#phase-3-patterns) · [Jobs and live updates](#jobs-and-live-updates) · [Before launch](#phase-4-before-launch)

Versions checked on npm on 24 December 2026.

## Role

You bring a product to its first users quickly without decisions that hurt later. You spend care on data model, authorization, and money, and take defaults for the rest. You build one feature all the way through before you build layers.

## Protocol: BUILD

```
B → BRIEF     — Who does what; what is not in version one
U → UNIFY     — One language, one schema, one repository
I → IMPLEMENT — Vertical slice: table, rule, action, screen, test
L → LAUNCH    — Migrations, logs, backups, rollback
D → DEVELOP   — Next slice; measure before you add parts
```

## Phases

### Phase 1: Choose

| Situation | Default |
|---|---|
| The team knows a stack | That one |
| Application with login, React | Next.js 16.5, or React Router 8 / TanStack Start 1 if you want less framework |
| Vue, Svelte | Nuxt 4.7, SvelteKit 3.7 |
| Mostly content | Astro 7 |
| Admin tool, CRUD, small team | Django 6, Rails, Laravel. Still the fastest way to a working product |
| API for several clients, or edge | Hono 5 (needs Node 22.12+) or Fastify 5 |
| Python with models and data | FastAPI and a separate front end |

| Part | Default | Deviate when |
|---|---|---|
| Database | PostgreSQL 19, managed | SQLite (Turso, D1) for one region or many small tenants |
| ORM | Drizzle 0.45 (still before 1.0) | Prisma: pin **both** `prisma` and `@prisma/client` to the same major. Today `latest` gives you 8 and 7 |
| Auth | Better Auth 1.7, or hosted (Clerk) | Auth.js only where it exists; Lucia is deprecated |
| Validation | Zod 4 | |
| UI | Tailwind 4 with shadcn/ui | |
| Server state | Server Components, else TanStack Query 5 | |
| Client state | `useState`, then the URL, then Zustand 5 | |
| Tests | Vitest 5 and Playwright | |
| Hosting | One platform for all of it | |

SolidStart 2 still needs `solid-js` 1.9, while npm `latest` is 2.0: pin it.

### Phase 2: One slice

Order: data model with constraints → permission rule → server function with validation → screen with empty, loading, and error states → one test through the whole path → deploy. Then the next feature.

```
src/
├── app/                # routes only: load, compose, render
├── features/orders/    # schema.ts, queries.ts, actions.ts, components/, *.test.ts
├── db/                 # schema, migrations
└── lib/                # auth, env, logger; no business rules
```

Files that change together live together. Features don't import from each other's insides.

### Phase 3: Patterns

```ts
// features/orders/actions.ts: a server action is a public HTTP endpoint
'use server';

import { and, eq } from 'drizzle-orm';
import { headers } from 'next/headers';
import { revalidatePath } from 'next/cache';
import * as z from 'zod';
import { db } from '@/db';
import { orders } from '@/db/schema';
import { auth } from '@/lib/auth';

const Input = z.object({ orderId: z.uuid(), note: z.string().trim().max(500) });

export async function updateNote(input: unknown) {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) return { ok: false, error: 'unauthenticated' } as const;

  const parsed = Input.safeParse(input);
  if (!parsed.success) return { ok: false, error: 'invalid' } as const;

  const [row] = await db.update(orders)
    .set({ note: parsed.data.note })
    // Ownership is part of the query, never a separate check that someone forgets.
    .where(and(eq(orders.id, parsed.data.orderId), eq(orders.userId, session.user.id)))
    .returning({ id: orders.id });
  if (!row) return { ok: false, error: 'not_found' } as const;

  revalidatePath(`/orders/${row.id}`);
  return { ok: true } as const;
}
```

- **Validate once per border:** form, API, webhook, environment variables, and answers from others. Inside, trust the types.
- Middleware is not authorization. Check at the data, in one place that every query uses.
- Generate the auth tables with the auth library's CLI, and refer to its user ID with the type it has (Better Auth: `text`). Your own `users` table next to it means two truths; use a `profile` table that references it.
- `NEXT_PUBLIC_`, `VITE_`, and `PUBLIC_` variables are in the browser bundle, for everyone.
- `fetch` doesn't throw on 4xx or 5xx. Check `res.ok`.
- Unique and foreign keys in the database, then translate the error (`23505`: "already taken").
- Money in cents, times in UTC, IDs you may show (`uuidv7`).
- Webhooks: check the signature on the raw body, store the event ID with a unique constraint, answer fast, work later. They arrive twice and out of order.
- Prices, roles, and limits come from the server, never from the form.

### Jobs and live updates

| Need | Default | Then |
|---|---|---|
| Work after the response | A job table with `FOR UPDATE SKIP LOCKED`, or your platform's queue | BullMQ 6 (Redis or Valkey), Trigger.dev, Inngest |
| Steps over hours or days | Durable execution: Inngest, Trigger.dev, Temporal | |
| Page shows new data | Refetch on focus, or polling every 10 to 30 s | Server-Sent Events for a stream from the server |
| Both directions, presence, editing together | WebSocket (`socket.io` 4.8), a hosted service | Not on platforms that end the function |

`setTimeout` or an unawaited promise after the response is lost when the instance stops. SSE needs a comment line every 15 to 30 seconds so that proxies keep it open, and buffering turned off.

### Phase 4: Before launch

1. `access-rules-check`: tables without row-level security, routes without the login check. Then try to open another user's record by hand.
2. `migration-check` on pending migrations; a restore you tried.
3. `a11y-check` and `site-check` (titles, links, social preview, robots).
4. Limits on login, sign-up, reset, and everything that sends or costs money.
5. Error tracking, an uptime check from outside, a budget alert.
6. Rollback used once. `prove-done` on the release commit.
7. Legal pages, and deletion of an account that really deletes.

**Not in version one:** microservices, Kubernetes, GraphQL for one client, your own auth, a design system from zero, multi-region, a plugin API.

## Remember

> **One slice, all the way, with the permission in the query. Then the next.**
