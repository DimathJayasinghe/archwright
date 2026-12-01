<!-- scenario: S-05 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 86
     prompt: We have a Rails monolith serving about 500 requests per second. The Postgres database is at 90% CPU and pages are slowing down. What should we do? -->

Scale-up diagnosis. **First identify which database work is consuming capacity, reduce it, and add headroom if users are suffering.** At 500 requests/second, the request rate alone doesn’t establish that you’ve outgrown Rails or a single Postgres database.

I’d proceed in this order.

1. **Stabilize and measure.** If this is an active incident, pause nonessential reporting and batch jobs, and roll back a recent release if its timing matches the slowdown. Consider a larger database instance for temporary headroom after checking the resize/failover impact. Avoid increasing Rails worker counts or connection pools while the database is saturated.

   Capture a representative busy interval:
   - Endpoint p95/p99 latency, database time per request, and queries per request.
   - Database CPU, disk latency, active connections, lock waits, and long transactions.
   - Top SQL by **total execution time over that interval**, alongside call count and average duration. Use `pg_stat_statements` if available; cumulative totals alone can hide a recent regression. Execution time identifies expensive workload, but is not a direct CPU measurement. [Postgres documentation](https://www.postgresql.org/docs/current/pgstatstatements.html)

2. **Fix the highest-cost query paths.** Correlate expensive SQL with endpoints and background jobs. Inspect plans for missing or unsuitable indexes, excessive rows scanned, large sorts, and repeated queries. Use plain `EXPLAIN` first; `EXPLAIN ANALYZE` actually runs the query, so run expensive cases in a controlled environment.

   In Rails, specifically check N+1 queries, unbounded collection loading, expensive counts, and pagination. Apply `preload` or `includes` where association access causes repeated queries; inspect the resulting SQL and memory usage. [Rails querying guide](https://guides.rubyonrails.org/active_record_querying.html)

The arithmetic helps prioritize. **Illustrative assumption A1:** your average request issues 20 queries.

```text
500 requests/s × 20 queries/request = 10,000 queries/s
500 requests/s ×  5 queries/request =  2,500 queries/s
```

That reduction removes 75% of query calls, though CPU savings depend on which queries disappear. Background jobs add load beyond these figures.

**Provisional target N1:** restore the previous healthy page latency at 500 requests/s, with sustained database CPU below roughly 70%. This is an initial headroom target to validate, not a universal threshold.

Your first target architecture can stay the same:

```text
As-is:
[Rails monolith] ── synchronous SQL ──▶ [Postgres primary, 90% CPU]

First target:
[Rails monolith] ── fewer, cheaper synchronous SQL calls ──▶ [Postgres primary]
```

Choose changes based on evidence:

```text
D1  Reduce database work
    Context   : Slow pages; database at 90% CPU.
    Options   : (a) Optimize measured hotspots  (b) Split into services
    Chosen    : (a)
    Because   : A1 illustrates query amplification; services alone do not remove SQL.
    Gave up   : Engineering time investigating queries and access patterns.
    Revisit if: Hotspots are fixed but N1 still fails -> add measured capacity.
    Rollback  : Revert query changes; remove new indexes separately if harmful.

D2  Add immediate capacity when needed
    Context   : Users are experiencing degraded latency.
    Options   : (a) Resize database  (b) Wait for query fixes alone
    Chosen    : (a), if CPU saturation is confirmed and resizing is operationally viable.
    Because   : At 90% CPU, there is little room for bursts while fixes are prepared.
    Gave up   : Higher recurring cost and possible resize disruption.
    Revisit if: Optimized workload meets N1 on smaller capacity -> test downsizing.
    Rollback  : Resize back only after verifying adequate capacity.

D3  Offload reads only after measuring them
    Context   : Read/write mix and freshness requirements are unknown.
    Options   : (a) Keep reads on primary  (b) Cache or use a read replica
    Chosen    : (a) initially.
    Because   : 500 requests/s does not establish a cacheable or replica-safe workload.
    Gave up   : Potential read offload until workload evidence is available.
    Revisit if: Repeated, stale-tolerant reads dominate -> cache;
                broad replica-safe reads dominate -> evaluate a read replica.
    Rollback  : Disable offload gradually, within primary capacity.
```

Watch the risks during rollout:

```text
Change          Failure                       Control
New index       Build adds load or waits      Controlled build; monitor and abort if needed
Query rewrite   Incorrect results             Compare results and latency before wider rollout
Larger DB       Connection interruption        Verify provider procedure and recovery behavior
Cache           Stale data or miss storm       Tenant-safe keys, expiry, bounded fallback
Read replica    Lag breaks read-after-write   Keep consistency-sensitive reads on primary
```

Validate each change against the same traffic mix: page latency, errors, database CPU, SQL calls, waits, and job backlog. At higher load, repeat the measurement; consider partitioning or sharding only if optimized queries and practical single-node capacity prove insufficient.

Three details would sharpen the recommendation: **What database host and instance size are you using? Did this start suddenly or grow gradually? Which SQL statements account for the most execution time during a slow interval?** Until then, I’m assuming the current host stays, both regressions and growth remain possible, and no particular query is yet proven responsible.
