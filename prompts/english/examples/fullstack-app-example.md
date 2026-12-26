# Example: the data layer of a todo app

> **Recorded on 24 December 2026** with Prisma 7.10.1, tRPC 11.37, Zod 4.6, TypeScript 6.0, Node 22.24, and PostgreSQL 16.16. The server code below was type-checked and tested. Sign-in and the browser part are described, **not built**.

**For:** developers who start a small full-stack app and want the part that is hard to change later to be right.
**Prompts:** [Full-Stack Development](../agents/fullstack-development-prompt.md), [Web Development](../project-types/web-development-prompt.md) · **Skill:** [`test-first`](../../../skills/test-first/SKILL.md)

## The task

"A todo app where everybody sees only their own list." One sentence, and the important word is "only".

## Analyze

- The rule "only your own" has to hold on the server for every operation, including the ones added next month.
- A phone sends a request twice when the answer gets lost. "Done" sent twice must stay done.
- Prisma 8 is out, with other packages and another client. This example stays on 7, which is supported until 22 June 2028. Install with a version: `npm i prisma@7 @prisma/client@7 @prisma/adapter-pg@7`. Without it, `npx prisma` fetches the command line tool of version 8.

## Plan

1. Schema, with an index for the one query that runs on every page view.
2. One procedure that knows the user. It takes the id from the session, never from the request.
3. The owner is part of every `where`. No "load, compare, then write".
4. Tests with two users before any page exists.

## Execute

```prisma
generator client {
  provider            = "prisma-client"
  output              = "../src/generated/prisma"
  importFileExtension = "ts"
}

datasource db {
  provider = "postgresql"   // the address is in prisma.config.ts
}

model User {
  id    String @id @default(cuid())
  email String @unique
  todos Todo[]
}

model Todo {
  id        String   @id @default(cuid())
  title     String
  completed Boolean  @default(false)
  userId    String
  user      User     @relation(fields: [userId], references: [id], onDelete: Cascade)
  createdAt DateTime @default(now())

  @@index([userId, createdAt])
}
```

```ts
// src/trpc.ts
export type Context = { userId: string | null }; // filled from the session, never from the request body

const t = initTRPC.context<Context>().create();

export const protectedProcedure = t.procedure.use(({ ctx, next }) => {
  if (!ctx.userId) throw new TRPCError({ code: 'UNAUTHORIZED' });
  return next({ ctx: { userId: ctx.userId, prisma } });
});
```

```ts
// src/todo.ts
const notFoundIfNone = ({ count }: { count: number }) => {
  if (count === 0) throw new TRPCError({ code: 'NOT_FOUND' });
};

export const todoRouter = router({
  list: protectedProcedure.query(({ ctx }) =>
    ctx.prisma.todo.findMany({
      where: { userId: ctx.userId },
      orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
      take: 100,
    })),

  create: protectedProcedure
    .input(z.object({ title: z.string().trim().min(1).max(200) }))
    .mutation(({ ctx, input }) =>
      ctx.prisma.todo.create({ data: { title: input.title, userId: ctx.userId } })),

  setCompleted: protectedProcedure
    .input(z.object({ id: z.string(), completed: z.boolean() }))
    .mutation(async ({ ctx, input }) =>
      notFoundIfNone(await ctx.prisma.todo.updateMany({
        where: { id: input.id, userId: ctx.userId },
        data: { completed: input.completed },
      }))),

  delete: protectedProcedure
    .input(z.object({ id: z.string() }))
    .mutation(async ({ ctx, input }) =>
      notFoundIfNone(await ctx.prisma.todo.deleteMany({
        where: { id: input.id, userId: ctx.userId },
      }))),
});
```

The tests call the router directly, as two users, against a real database:

```ts
test('nobody can complete or delete a todo of someone else', async () => {
  const todo = await ada.create({ title: 'buy bread' });
  await assert.rejects(ben.setCompleted({ id: todo.id, completed: true }), { code: 'NOT_FOUND' });
  await assert.rejects(ben.delete({ id: todo.id }), { code: 'NOT_FOUND' });
  assert.equal((await ada.list())[0].completed, false);
});
```

```text
$ npx tsc && npm test
ok 1 - a list shows only your own todos
ok 2 - nobody can complete or delete a todo of someone else
ok 3 - "done" sent twice is still done
ok 4 - no session, no data
ok 5 - a title of spaces is refused
```

## Iterate: do the tests hold the two rules?

Break each rule on purpose, once.

| Change | Type check | Tests |
|---|---|---|
| Forget `userId` in the `where` of `setCompleted` | Passes | Test 2 fails |
| `toggle` instead of `setCompleted`: read, then write the opposite | Passes | Test 3 fails |

End-to-end types find neither. They prove that the shapes fit, and both mistakes have the right shape.

## Next, in this order

1. **Sign-in** with a maintained library or service, and a limit on attempts. `Context.userId` comes from its session.
2. **One page**: list and form. Send `setCompleted` with the state you want, show it at once, and go back if the server refuses.
3. **Deploy that**, then add the rest. The [web development prompt](../project-types/web-development-prompt.md) has the defaults for rendering and caching.
