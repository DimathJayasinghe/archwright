<!-- scenario: S-05 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 66
     prompt: We have a Rails monolith serving about 500 requests per second. The Postgres database is at 90% CPU and pages are slowing down. What should we do? -->

Scale-up diagnosis: **reduce database work per request, and buy headroom if users are already suffering.** Keep the Rails monolith while you identify the bottleneck; 500 requests/second alone doesn’t justify changing the architecture.

Assumption A1: you want an incremental fix on your current hosting platform. Proposed target N1: restore normal page p95 latency and keep sustained database CPU below roughly 70% at today’s peak traffic, leaving burst capacity.

**First, establish what is consuming the database.**

- Correlate the slowdown with deployments, traffic changes, scheduled jobs, and specific endpoints.
- Use `pg_stat_statements`, if already enabled, to rank queries by **execution time accumulated during the incident**, alongside calls and mean latency. Compare snapshots rather than lifetime totals. Execution time is not CPU time, but it helps identify expensive workloads. Enabling the module may require a restart, so don’t restart an overloaded production database just to collect it. [PostgreSQL documentation](https://www.postgresql.org/docs/current/pgstatstatements.html)
- Inspect active queries, wait events, blocking transactions, disk latency, and connection counts. Distinguish CPU saturation from lock waits or storage pressure before tuning.
- Trace slow Rails requests: SQL calls per request, repeated association lookups, large result sets, expensive counts, and background-job queries. Record the affected tables, filters, joins, sorting, and read/write mix before choosing indexes or caching.

The useful arithmetic is:

```text
Database queries/sec = 500 × average SQL queries/request + background queries/sec

Illustrative assumption:
20 queries/request -> 10,000 foreground queries/sec
 5 queries/request ->  2,500 foreground queries/sec
```

That is 75% fewer query calls, though CPU savings depend on which queries disappear.

The initial architecture change can be this small:

```text
As-is:
[Rails monolith] -- 1: synchronous SQL --> [Postgres at 90% CPU]

Initial target:
[Rails monolith] -- 1: fewer, cheaper synchronous SQL --> [Same Postgres]
```

Proceed in this order; emergency relief and diagnosis can happen together.

```text
D1  Stabilize service
    Context   : 90% CPU and slowing pages.
    Options   : (a) reduce nonessential load  (b) temporarily increase DB capacity
    Chosen    : (a) immediately where safe; (b) if saturation persists.
    Because   : N1 needs headroom while diagnosis proceeds.
    Gave up   : delayed jobs or extra hosting cost; resizing may interrupt service.
    Revisit if: CPU falls but latency stays high -> investigate waits and app time.
    Rollback  : restore job concurrency gradually; downsize only after validation.

D2  Fix the dominant query workloads
    Context   : SQL cost and calls per request are not yet measured.
    Options   : (a) targeted query/index fixes  (b) split into services
    Chosen    : (a), guided by incident measurements.
    Because   : 500 requests/sec does not establish a service-boundary problem.
    Gave up   : engineering time; extra indexes cost storage and write throughput.
    Revisit if: tuned queries still saturate the DB at peak -> evaluate D3.
    Rollback  : revert query changes; remove problematic indexes safely.

D3  Add capacity only for the measured remaining workload
    Context   : residual saturation after D2.
    Options   : (a) larger primary  (b) cache or read replica
    Chosen    : (a) for broad CPU pressure; (b) only for suitable measured reads.
    Because   : N1 requires reducing primary utilization without breaking correctness.
    Gave up   : recurring cost; caching adds invalidation, replicas add lag.
    Revisit if: peak latency or CPU misses N1 -> remeasure the dominant workload.
    Rollback  : disable new routing gradually, preserving primary capacity.
```

For D2, common Rails wins are eager-loading demonstrated N+1 associations, bounding result sets, and matching indexes to actual query predicates and ordering. Rails provides `preload` and `includes`; inspect their generated SQL and memory impact. [Rails guide](https://guides.rubyonrails.org/active_record_querying.html#eager-loading-associations)

Validate expensive query plans on representative data. Remember that `EXPLAIN ANALYZE` executes the query. Plan production index builds carefully: even concurrent builds consume resources.

Watch these rollout risks:

```text
Change          Failure                  Check / mitigation
Throttle jobs   Backlog grows            Monitor oldest-job age; resume gradually
Add index       Build overloads DB       Monitor CPU, I/O, locks; cancel if necessary
Rewrite query   Results change           Compare correctness and endpoint latency
Add cache       Stale or exposed data    Explicit expiry; tenant/auth-aware keys
Add replica     Stale reads              Monitor lag; keep freshness-critical reads on primary
```

Compare before/after at similar traffic: page p95/p99, errors, DB CPU, SQL calls/request, query execution time, waits, and job backlog. Avoid increasing Rails concurrency blindly—it can increase database pressure.

What database size and hosting platform are you using, did this begin suddenly, and which queries dominate execution time during the slowdown?
