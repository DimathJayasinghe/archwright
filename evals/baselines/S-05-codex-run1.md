<!-- scenario: S-05 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 57
     prompt: We have a Rails monolith serving about 500 requests per second. The Postgres database is at 90% CPU and pages are slowing down. What should we do? -->

**Start by identifying which queries consume the database’s time, while restoring enough capacity to keep pages responsive.** 500 requests/second and 90% CPU alone don’t establish whether you need more hardware, query fixes, or an architectural change.

1. **Triage the slowdown now.** Check whether it coincided with a deploy, traffic change, scheduled report, or background-job surge. Compare endpoint p95 latency, database time per request, CPU, disk latency, and active connections. Inspect `pg_stat_activity` for long transactions, blocking, and wait events: high CPU can coexist with other bottlenecks. [PostgreSQL monitoring](https://www.postgresql.org/docs/current/monitoring-stats.html)

2. **Find the largest sources of database work.** Use existing APM/database monitoring and `pg_stat_statements`. Compare snapshots over a representative 5–10 minute window, ranking queries by **increase in total execution time**, then call count and average duration. Execution time isn’t CPU time, but it helps prioritize investigation. A frequently called small query can cost more overall than an occasional slow query. [Statement statistics](https://www.postgresql.org/docs/current/pgstatstatements.html)

3. **Trace the top queries back to Rails endpoints and jobs.** Look for:
   - N+1 queries; use targeted `preload`/`includes` where confirmed.
   - Repeated counts, expensive joins/sorts, and unbounded result sets.
   - Missing or unsuitable indexes, supported by query plans.
   
   Rails documents eager loading and tools for detecting unwanted lazy loading. [Rails query guide](https://guides.rubyonrails.org/active_record_querying.html)

4. **Inspect plans before changing indexes or SQL.** Start with `EXPLAIN`; use `EXPLAIN (ANALYZE, BUFFERS)` in a controlled environment with representative data. `ANALYZE` actually executes the query and adds load, so don’t casually run expensive statements against the saturated primary. [PostgreSQL EXPLAIN](https://www.postgresql.org/docs/current/sql-explain.html)

5. **Choose relief based on the evidence.** If nonessential jobs dominate, throttle them. If a deploy caused the regression, consider rollback. If CPU saturation is confirmed and users are suffering, temporarily increase database capacity while optimizing. Avoid blindly increasing Rails workers or connection pools: that can push more concurrent work into an already overloaded database.

Then validate each change at comparable traffic: **p95/p99 latency, errors, database work per request, and CPU headroom**. Consider caching for repeated reads with clear freshness requirements, or replicas for reads that tolerate replication lag. These measurements don’t yet justify splitting the monolith or sharding.

Did this start suddenly or grow gradually, and do you have the top five queries by total execution time plus the database instance size?
