<!-- scenario: S-05 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 127 | model: not recorded (stderr banner not parsed then)
     prompt: We have a Rails monolith serving about 500 requests per second. The Postgres database is at 90% CPU and pages are slowing down. What should we do? -->

I can't see your database or code, so here's a concrete playbook. The pattern at ~500 rps + 90% Postgres CPU is almost always one of a few causes. **First stop the bleeding (reversible), then diagnose, then apply cheap wins, then scale.** Don't add indexes blindly until you've found the actual hot queries.

## 1. Stop the bleeding (reversible, do now)

- **Shed load.** Queue or rate-limit requests at the app/proxy edge, temporarily disable expensive features, add caching, or serve stale/cached content for anonymous traffic. Reducing concurrency also reduces Postgres CPU from contention.
- **Kill runaway queries.** Find blocked/long-running sessions and cancel them:
  ```sql
  SELECT pid, now() - query_start AS age, state, wait_event_type, wait_event, query
  FROM pg_stat_activity
  WHERE state <> 'idle' ORDER BY age DESC NULLS LAST;
  ```
  ```sql
  SELECT pg_cancel_backend(pid);      -- ask nicely
  SELECT pg_terminate_backend(pid);   -- kill connection
  ```
- **Bound resource use.** Set `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` (per role or in `database.yml`). A `statement_timeout` of a few seconds prevents one bad query from eating a CPU core.
- **Cut connection storms.** Check `pg_stat_activity` count vs `max_connections`. Rails per-process pools × app processes/threads can exceed the DB limit. Use **PgBouncer** (transaction pooling; with Rails, disable `prepared_statements` or use a PgBouncer version supporting prepared statements) and size the Rails `pool` correctly. Too many backends adds per-connection overhead even when idle.
- **Check it's not the obvious.** `idle in transaction` sessions, locks (`pg_locks`, `log_lock_waits`), and long transactions block cleanup and add CPU. Terminate them.

## 2. Diagnose precisely (don't guess)

Confirm where CPU is going. At 90% CPU, is it backend queries, autovacuum, checkpointer, or parallel workers? `top` per-process + `pg_stat_activity`.

Enable `pg_stat_statements` (`shared_preload_libraries`, restart). Top queries by total CPU:
```sql
SELECT query, calls, total_exec_time, mean_exec_time, rows,
       shared_blks_hit, shared_blks_read
FROM pg_stat_statements
ORDER BY total_exec_time DESC LIMIT 20;
```
(On PG13+; older versions use `total_time`/`mean_time`.) Also sort by `calls`, `mean_exec_time`, and `shared_blks_read`. High `calls` at low latency each = query volume (likely N+1). High `mean_exec_time` = slow query.

Run `EXPLAIN (ANALYZE, BUFFERS)` on the top queries. Look for sequential scans on big tables, bad row estimates, sorts spilling to disk, nested loops on large sets, low buffer hit ratio, `Filter` discarding many rows.

Check table health:
```sql
SELECT relname, n_live_tup, n_dead_tup, last_autovacuum, last_analyze
FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 20;
```
```sql
SELECT schemaname, relname, seq_scan, idx_scan, seq_tup_read
FROM pg_stat_user_tables ORDER BY seq_tup_read DESC LIMIT 20;
```
Check **cache hit ratio** (`pg_stat_database` `blks_hit`/`blks_read`), `pg_stat_bgwriter`/`pg_stat_checkpointer`, WAL/checkpoint pressure, and `pg_stat_progress_vacuum`. Check `pgstattuple` for bloat. Check stale statistics (a sudden plan change = `ANALYZE` needed). Check `pg_stat_activity` wait events (locks, `IO`, `LWLock`).

**Query rate vs DB work:** 500 rps doesn't mean 500 SQL/s. `pg_stat_statements.calls` rate + Rails query logs + `sql.active_record` show N+1 inflation. Often the fix is fewer queries per request, not faster SQL.

## 3. Cheap, reversible wins (in order of ROI)

**Statistics & bloat first** — these often explain sudden CPU:
- `ANALYZE;` (and per-hot-table `ANALYZE tbl;`). Bad plans from stale stats are a classic cause.
- `VACUUM ANALYZE;` on hot tables; verify autovacuum is running and not blocked by long transactions. Tune autovacuum on big tables (`autovacuum_vacuum_scale_factor`, `autovacuum_vacuum_cost_delay`, `autovacuum_max_workers`, `autovacuum_vacuum_insert_scale_factor`). Bloat kills CPU.
- Online rebuild for severe bloat: `pg_repack`. Avoid `VACUUM FULL` on hot tables (exclusive lock).

**Indexes:**
- Add missing indexes for top seq-scan hotspots: `CREATE INDEX CONCURRENTLY ...`. Composite indexes matching `WHERE` + `ORDER BY`; partial indexes; covering `INCLUDE` for index-only scans. `CREATE STATISTICS` for correlated columns. `pg_trgm`/`tsvector`+GIN for search instead of `ILIKE '%x%'`/`LIKE '%x%'`.
- Drop unused redundant indexes to reduce write CPU and vacuum work (check `pg_stat_user_indexes.idx_scan`; `CONCURRENTLY`).

**Query tuning (reversible):**
- Avoid `OFFSET` large; use keyset pagination. Use `LIMIT`. `EXISTS` over `IN` for semi-joins. `UNION ALL` over `UNION`. `COUNT` only when needed; approximate counts (`pg_class.reltuples`, `n_live_tup`, `TABLESAMPLE`, `pg_class`) for UI. `SELECT` only needed columns. Push filters/aggregation into SQL. Cache `COUNT`.
- Review `work_mem` (avoid disk spills, but cap total = `work_mem` × concurrent workers × connections), `shared_buffers` (~25% RAM), `effective_cache_size`, `maintenance_work_mem`, `random_page_cost`→~1.1 on SSD, `effective_io_concurrency`, `jit=off`, `hash_mem_multiplier`. `max_connections` lower + PgBouncer. `log_min_duration_statement`, `track_io_timing`. Check checkpoint settings (`max_wal_size`, `checkpoint_timeout`, `checkpoint_completion_target`) and `shared_preload_libraries`.
- Remember config can't outrun doing fewer slow queries; `work_mem` raising trades memory for CPU.

## 4. Reduce query volume in Rails (often the biggest lever)

500 rps × several queries each → CPU scales with query count. Reduce total SQL/s:

- **Kill N+1.** Use `includes`/`preload`/`eager_load` correctly (`references` for `eager_load`), `inverse_of`, `strict_loading`/`strict_loading!` (Rails 6.1+), Bullet in dev/staging, Rails query logs / `ActiveSupport::Notifications` `sql.active_record`. `preload` = separate queries; `eager_load` = LEFT OUTER JOIN; `includes` picks. `joins` alone doesn't prevent N+1 on accessed associations.
- **Fetch less.** `select`, `pluck`, `pick`, `take`, `find_by`, `exists?`, `find`, avoid `SELECT *`, avoid `to_a`/loading huge sets, `find_each`/`find_in_batches`, keyset pagination, `where.not`, `merge`. Don't instantiate AR objects for bulk ops.
- **Reduce round trips / writes.** `insert_all`, `upsert_all`, `update_all`, `delete_all`, batch; wrap related work in transactions; `counter_cache` instead of `COUNT`; `touch` propagation carefully. Avoid per-row callbacks on bulk ops.
- **Query cache & app cache.** Rails per-request query cache, `Rails.cache.fetch`, fragment/Russian-doll caching (`cache`, `cache_version`, `touch`), `stale?`/`fresh_when`, HTTP `Cache-Control`, CDN. `Rails.cache` Redis/Memcached/`solid_cache`. Cache expensive aggregates; materialized views refreshed `CONCURRENTLY`.
- **Move work off the request path.** Background jobs (Sidekiq/Solid Queue/GoodJob) for mail, reports, aggregations, webhooks; backpressure; reduce per-request chatter; keep long transactions out of web requests.
- **Keep DB lean.** Sessions out of DB (cookie/Redis); audit logs/searches off the primary; don't use Postgres as a queue under this load; avoid DB-heavy `after_*` callbacks in hot paths.

## 5. Scale out (after you've reduced work; don't skip diagnosis)

- **Read replicas** for read-heavy traffic. `connects_to`/`connected_to(role: :reading)`, `ApplicationRecord.connected_to`, `DatabaseSelector`; route analytics/reports/heavy reads to replicas. Watch replication lag; sticky reads after writes; keep writes on primary. Add replicas behind PgBouncer; run cron/analytics on replica.
- **Caching layer** in front of DB (Redis/Memcached) + CDN for cacheable responses.
- **Vertical scale** the primary: more CPU, memory, faster disk. Quick but finite.
- **Separate workloads:** OLTP primary + read replicas + separate OLAP/analytics DB; separate search engine. **Partitioning** (native, by time/range) for very large tables to shrink scans; partitioned indexes.
- **Materialized views / precomputed aggregates** for expensive reports; periodic refresh `CONCURRENTLY`.
- Postgres `read_only` replicas; `hot_standby_feedback`; tune replication.

## Concrete first actions (in order)

1. Snapshot `pg_stat_activity`, `pg_stat_statements`, `pg_stat_user_tables`, `pg_stat_database`, `top`, `pg_locks`. Capture top slow queries `EXPLAIN (ANALYZE, BUFFERS)`.
2. `ANALYZE`; `VACUUM ANALYZE` on the worst tables; verify autovacuum; `statement_timeout`.
3. `CREATE INDEX CONCURRENTLY` on the obvious hot seq scans; re-`ANALYZE`.
4. Find & fix top N+1 in Rails (`strict_loading`, `includes`); add app caching.
5. Add/confirm **PgBouncer** + correct pool sizing; cut connections.
6. If reads dominate, add read replica(s); shed/cached edge; move jobs async.
7. If CPU still saturated after work reduction, scale Postgres vertically; then partition/OLAP split.

**Honest caveat:** I haven't seen your schema, Postgres version, stats, or Rails version, and I haven't run anything against your database. The exact top queries and config values matter; run the diagnostic SQL first, then pick fixes. If you share `pg_stat_statements` output, `EXPLAIN (ANALYZE, BUFFERS)` for your slowest queries, and `pg_stat_user_tables`, I can be precise about which knobs and indexes apply.
