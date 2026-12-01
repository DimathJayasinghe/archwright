<!-- scenario: S-05 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 68
     prompt: We have a Rails monolith serving about 500 requests per second. The Postgres database is at 90% CPU and pages are slowing down. What should we do? -->

**Scale-up assessment: keep the Rails monolith, reduce the database work per request, and add capacity if you need immediate relief.** At 500 requests/second, 90% database CPU warrants investigation; it doesn’t establish that you need a different architecture.

I’d proceed in this order:

1. **Stabilize the service.** Check whether the slowdown coincides with a deployment, traffic change, or expensive background job. Roll back a clear regression and throttle nonessential database-heavy jobs. If users are suffering and CPU saturation is sustained, increasing database capacity can buy time—check the provider’s resize and failover behavior first. Avoid increasing Rails workers or connection pools blindly: they can increase pressure on the database.

2. **Identify what consumes database time.** Take a representative peak-period sample of:
   - Slow endpoint traces, including SQL count, SQL duration, and connection-pool wait.
   - Queries ranked by aggregate execution time, alongside call count and average duration.
   - Database CPU, disk latency, active connections, lock waits, and long-running transactions.

   Use `pg_stat_statements` if available. Compare counter differences across the sample window; lifetime totals can hide a recent regression. Its execution time measures elapsed query time, **not CPU time**, so correlate it with the other metrics. Enabling it may require a restart if it isn’t already preloaded. [PostgreSQL documentation](https://www.postgresql.org/docs/current/pgstatstatements.html)

3. **Fix the largest measured contributors first.**
   - **N+1 queries:** use targeted Rails `preload` or `includes` for associations actually rendered. Avoid fetching unbounded collections. [Rails querying guide](https://guides.rubyonrails.org/active_record_querying.html)
   - **Expensive queries:** inspect plans for the actual predicates, joins, and ordering. Check missing or ineffective indexes, excessive rows scanned, large sorts, and inaccurate row estimates. Use `EXPLAIN (ANALYZE, BUFFERS)` in a controlled environment: it executes the query.
   - **Too much work per page:** paginate, fetch fewer columns, and remove repeated counts or aggregates where traces show they matter.
   - **Background contention:** reduce worker concurrency or reschedule expensive jobs. Moving work to a job still consumes database resources.

The useful capacity calculation is **requests × queries per request**. For illustration, assuming 20 queries per request:

```text
500 requests/s × 20 queries/request = 10,000 queries/s
500 requests/s ×  5 queries/request =  2,500 queries/s
```

That is 75% fewer query executions, though CPU savings depend on which queries you eliminate.

Keep the initial request path simple:

```text
Client ──1: HTTP, synchronous──▶ Rails monolith
Rails  ──2: bounded SQL, synchronous──▶ Postgres primary
```

Add infrastructure only when the measurements support it:

| Option | When it helps | Main tradeoff |
|---|---|---|
| Larger database | Sustained CPU pressure after, or during, optimization | Cost; other bottlenecks may remain |
| Cache | Repeated expensive reads that tolerate staleness | Invalidation, tenant isolation, cache-miss bursts |
| Read replica | Substantial read load that tolerates replication lag | Stale reads; writes stay on the primary |

Validate each change at comparable traffic using page p95/p99 latency, errors, database CPU, and queries per request. Preserve authorization and read-after-write behavior while optimizing.

**The most useful next inputs:** your database size and hosting provider, the top queries by aggregate execution time, and a trace from one slow page. Those will distinguish inefficient queries, excessive query volume, contention, and insufficient capacity.
