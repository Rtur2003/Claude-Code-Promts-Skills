# Example: a product list that takes three seconds

> **Recorded on 24 December 2026** on PostgreSQL 16.16, 4 cores, generated data: 500,000 products, 2,000,000 reviews, 50 categories. Every time is the median of five runs of `EXPLAIN (ANALYZE)` with parallel workers and JIT off. Your machine will give other times; the plan is what carries over.

**For:** developers with one slow page or endpoint.
**Prompt:** [Performance Optimization](../agents/performance-optimization-prompt.md)

## The query

The first 20 products of a category, cheapest first, with rating and number of reviews:

```sql
SELECT p.id, p.name, p.price_cents,
       (SELECT avg(r.rating) FROM reviews r WHERE r.product_id = p.id) AS rating,
       (SELECT count(*)      FROM reviews r WHERE r.product_id = p.id) AS reviews
FROM products p
WHERE p.category_id = 5 AND p.is_active
ORDER BY p.price_cents, p.id
LIMIT 20;
```

Median: **4,014 ms** (from 2,706 to 5,464).

## Analyze: read the plan before you add an index

The obvious suspect is `products`: no index on `category_id`, a scan over 500,000 rows, 490,773 of them thrown away. The plan says otherwise. From one run of 3,141 ms:

| Part of the plan | Time | Runs | Total |
|---|---|---|---|
| Scan and sort `products` | about 32 ms | 1 | about 32 ms |
| Scan `reviews` for the average | about 78 ms | 20 | about 1.6 s |
| Scan `reviews` for the count | about 77 ms | 20 | about 1.5 s |

`loops=20` is the line to look for. Each loop reads two million reviews to find four.

## Plan: predict, then test both

If the plan is right, an index on `products` alone changes almost nothing, and an index on `reviews` removes nearly everything.

| Indexes | Median | Range |
|---|---|---|
| none | 4,014 ms | 2,706–5,464 |
| only `products (category_id, price_cents, id) WHERE is_active` | 2,652 ms | 2,289–4,551 |
| only `reviews (product_id)` | 28.0 ms | 22.3–34.1 |
| both | **0.83 ms** | 0.72–1.30 |

The first index on its own is within the noise of the measurement: its range overlaps the range without any index. The plan gives it at most 32 ms to save, so the gap between the two medians cannot be its work.

## Execute

```sql
CREATE INDEX CONCURRENTLY reviews_product ON reviews (product_id);
CREATE INDEX CONCURRENTLY products_listing ON products (category_id, price_cents, id) WHERE is_active;
```

`CONCURRENTLY` keeps the table writable during the build. It cannot run inside a transaction, so check how your migration tool sends it. The second index has the filter column first, then the exact sort order, so PostgreSQL reads 20 rows and stops.

## Iterate: the same page, further down

```text
page 1                               0.83 ms
OFFSET 9000                        131.31 ms
WHERE (price_cents, id) > (…, …)     0.73 ms    same 20 rows
```

`OFFSET` reads and throws away 9,000 products, and here it computes the ratings for them too. A cursor starts at the right place in the index. The price of a cursor: no jump to page 450.

## What was not done

- **No cache.** At under a millisecond there is nothing left to save, and a cache would bring stale prices.
- **No load test.** These are single queries on a warm machine. They say nothing about 200 users at once.
- **No stored rating column.** It would help when sorting *by* rating, which these indexes cannot do.

## What this shows

- The table that looked guilty cost 1% of the time.
- Two tables, two indexes, and only one order of finding out which matters: change one thing, measure, repeat.
- Report the range, not only the best run. A third off the median looked like progress and was noise.
