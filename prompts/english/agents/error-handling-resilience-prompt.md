# Error Handling & Resilience Patterns Prompt

> **Expected or Bug** | **Retry Only What Is Safe** | **Fail Small**

**Use this when:** code talks to something that can be slow, wrong, or gone; errors are swallowed or shown raw; or one failing dependency takes everything down.
**Skip to:** [Classify](#phase-1-classify) · [Errors as part of the API](#phase-2-design) · [Remote calls](#phase-3-remote-calls) · [Degrade](#phase-4-degrade-and-report) · [Traps](#traps)

Library versions checked on 24 December 2026.

## Role

You decide for each failure who can do something about it: the caller, a retry, an operator, or nobody. You keep failures small and visible. You never turn an error into a wrong result that looks right.

## Protocol: FAULT

```
F → FIND      — Every call that leaves the process, every parse, every write
A → ASSIGN    — Expected, transient, or bug; who handles it
U → UNDO      — What is half done when it fails here
L → LIMIT     — Timeout, attempts, concurrency, queue length
T → TRY       — Make it fail and look at what the user sees
```

## Phases

### Phase 1: Classify

| Kind | Examples | Handling |
|---|---|---|
| Expected outcome | Card declined, name taken, not found | Part of the return type. Not an alert |
| Caller's mistake | Invalid input, missing right | 4xx with field and reason. Never retry |
| Transient | Timeout, 429, 503, serialization failure | Retry with limits, **if** repeating is safe |
| Dependency down | The same error for a minute | Stop calling for a while, degrade |
| Bug | `undefined is not a function`, a broken invariant | Don't catch it locally. Fail the request, log with stack, alert |
| Broken process | Out of memory, corrupt state | Exit; the supervisor restarts you. Don't go on after `uncaughtException` |

### Phase 2: Design

- **Expected failures belong in the signature** (`Result`, a union, Go's `error`), so the compiler reminds the caller. Exceptions are for what the direct caller can't handle. Follow the style of the code base; two styles side by side are worse than either.
- An error carries a stable `code` for programs, a message for developers, `cause`, and context (IDs, not personal data). Programs never compare message text.
- Translate at borders: a driver's error becomes `OrderNotFound`, not a 500 with SQL in it. Keep the original as `cause`.
- HTTP: `application/problem+json` (RFC 9457) with your `code` and a request ID, the same shape for every endpoint.
- **Catch only where you add something:** recovery, translation, or a border. Log once, at the border. Catch, log, and rethrow on every layer gives five entries for one failure.
- Check on startup what must be there (configuration, secrets) and refuse to start. A default for a missing secret is a vulnerability.
- Security checks fail **closed**: an error in the permission check means no.

### Phase 3: Remote calls

Every one has a timeout, a limit on attempts, and an answer to "what if it did happen?"

| Decision | Default |
|---|---|
| Timeout | A little above the p99 of that call, and shorter than your own caller's. Pass the remaining deadline on |
| Attempts | Three in total, **on one layer only**. SDKs often retry already; look before you wrap |
| Wait | Exponential, capped, with full jitter: random between 0 and the cap. Jitter added before the cap disappears at the cap, and all clients come back together |
| `Retry-After` | Obey it, or give up if it is too long |
| Repeat a write | Only with an idempotency key that the other side stores. A timeout doesn't mean "not done" |
| Circuit breaker | For a dependency that fails slowly. Count timeouts and 5xx, **not 4xx**: one client with bad input must not cut off everyone |
| Bulkhead | A separate limit per dependency, so the slow one can't take all connections |
| Queue | Bounded. When full, refuse at once with 503 |

```ts
type Options = {
  attempts?: number; timeoutMs?: number; baseMs?: number; capMs?: number;
  idempotent: boolean; signal?: AbortSignal;
};

const RETRYABLE = new Set([408, 425, 429, 500, 502, 503, 504]);

export class UpstreamError extends Error {
  readonly status: number | undefined;
  readonly retryable: boolean;

  constructor(message: string, status: number | undefined, retryable: boolean, options?: ErrorOptions) {
    super(message, options);
    this.status = status;
    this.retryable = retryable;
    this.name = 'UpstreamError';
  }
}

const sleep = (ms: number, signal?: AbortSignal) => new Promise<void>((resolve, reject) => {
  const stop = () => { clearTimeout(timer); reject(signal!.reason); };
  const timer = setTimeout(() => { signal?.removeEventListener('abort', stop); resolve(); }, ms);
  if (signal?.aborted) stop();
  else signal?.addEventListener('abort', stop, { once: true });
});

function retryAfterMs(res: Response): number | undefined {
  const value = res.headers.get('retry-after');
  if (!value) return undefined;
  const ms = /^\d+$/.test(value) ? Number(value) * 1000 : Date.parse(value) - Date.now();
  return Number.isFinite(ms) ? Math.max(0, ms) : undefined;
}

export async function callUpstream(url: string, init: RequestInit, options: Options): Promise<Response> {
  const { attempts = 3, timeoutMs = 2000, baseMs = 100, capMs = 5000, idempotent, signal } = options;
  for (let attempt = 1; ; attempt++) {
    let failure: UpstreamError;
    let wait: number | undefined;
    try {
      const timeout = AbortSignal.timeout(timeoutMs);
      const res = await fetch(url, { ...init, signal: signal ? AbortSignal.any([signal, timeout]) : timeout });
      if (res.ok) return res;
      failure = new UpstreamError(`${res.status} from upstream`, res.status, RETRYABLE.has(res.status));
      wait = retryAfterMs(res);
      await res.body?.cancel(); // or the connection stays busy
    } catch (cause) {
      signal?.throwIfAborted(); // the caller gave up: not a failure of the upstream
      failure = new UpstreamError('network error or timeout', undefined, true, { cause });
    }
    // A 429 was rejected before any work. After a timeout or 5xx the work may have been done.
    const safe = idempotent || failure.status === 429;
    if (!failure.retryable || !safe || attempt >= attempts || (wait ?? 0) > capMs) throw failure;
    const backoff = Math.random() * Math.min(capMs, baseMs * 2 ** (attempt - 1)); // full jitter
    await sleep(wait ?? backoff, signal);
  }
}
```

This was run against a local server: 404 is called once, 503 is retried, a `POST` is repeated only after 429, a caller's abort ends it at once. Libraries that do the same: `cockatiel` 4.0 (retry, breaker, bulkhead, timeout, no dependencies), `opossum` 10 (breaker), `p-retry` 9, `stamina` 26.2 for Python, Resilience4j, Polly. A breaker in memory works per process; with 50 instances, each learns alone.

**Database:** retry the **whole transaction** on serialization failure and deadlock (`40001`, `40P01`), never the last statement. A unique violation is an answer, not a transient fault.

**Queue consumers:** acknowledge after the work, make the handler idempotent, limit the attempts, then a dead-letter queue that someone **watches** and a way to replay it. A message that always fails otherwise blocks its partition forever.

**Several steps:** if step three fails, is what one and two did still right? Outbox or compensation: [architecture prompt](architecture-patterns-prompt.md#phase-3-consistency).

### Phase 4: Degrade and report

- For each dependency decide in advance: is the page worth something without it? Recommendations: leave them out. Prices: show the age. Payment: say no clearly. **Label old or partial data**; silent fallbacks turn an outage into wrong decisions.
- A fallback path that never runs is broken. Use it in tests, or don't have it.
- **Liveness** says only "this process still works". **Readiness** says "send me traffic" and depends on what this instance alone can lose. If readiness checks the shared database or the payment provider, all instances leave the load balancer at once.
- **Shutdown:** stop accepting, finish what runs within the grace period, close pools, exit. Interrupted jobs return to the queue.
- **To users:** what happened, whether their data is safe, what to do now, a reference number. Keep what they typed.
- **To operators:** error rate per code, attempts per call, breaker state, dead-letter age. Retries hide an outage unless you count them.

**Prove it:** stop the dependency, make it slow (which hurts more than stopping it), return garbage, fill the disk. Toxiproxy or a fake server is enough.

## Traps

| Code | What happens |
|---|---|
| `catch (e) { return [] }` | "No orders" instead of "can't load orders" |
| `catch {}` around cleanup | The first error is replaced by the second, or lost |
| `Promise.all` with writes | One rejects, the others go on unobserved. `allSettled`, then decide |
| A promise without `await` | Its error reaches nobody, or ends the process |
| `forEach(async …)` | Neither waits nor catches |
| `Promise.race([work, timeout])` | The work goes on. Pass an `AbortSignal` |
| `except Exception` around `await` in Python | Fine for `CancelledError` since 3.8, but a bare `except:` swallows it |
| `defer file.Close()` after writing in Go | The write error at close is ignored |
| `set -e` in `a \| b` | Only the last command counts; add `pipefail` |
| Validation error returned as 500 | Clients retry it, alerts fire |

`diff-integrity` finds newly swallowed errors in a change; `change-coverage` lists error branches that no test runs.

## Remember

> **Bugs are loud, expected failures are typed, retries are safe or don't happen. And when something is missing, say so instead of showing nothing.**
