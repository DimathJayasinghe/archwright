# Data stores

When to read this: choosing a database or storage engine, designing a schema and indexes, deciding between
SQL and NoSQL, planning replication, partitioning, or schema migrations.

## Contents
1. Choose from access patterns
2. Store families
3. Indexing and query shape
4. Replication
5. Partitioning (sharding)
6. Transactions and isolation
7. Schema changes
8. Backup and restore

## 1. Choose from access patterns

Write down, in this order: entities and their keys; the read and write operations with their rates;
which reads need the latest write; which writes must be atomic together; data size and retention. Only
then name a store. A store is a bundle of trade-offs, not a brand.

Default: one relational database (PostgreSQL or MySQL family) until a number or a requirement says
otherwise. It gives transactions, constraints, flexible queries, and a large operational knowledge base.

## 2. Store families

| Family | Choose when | Be careful about |
| - | - | - |
| Relational | Related entities, transactions, ad hoc queries, strong constraints, modest to large scale | Write scale beyond one primary needs partitioning work |
| Key-value | Lookups by one key, very high rate, simple values, predictable latency | No ad hoc queries; secondary access needs extra keys |
| Document | Self-contained records with varied shape, reads by one aggregate | Cross-document transactions and joins are weak or costly |
| Wide-column | Huge write volume, time-ordered or partition-keyed access, known queries | Query-first modeling; no flexible joins; hot partitions |
| Search index (inverted) | Full-text, filters, facets, relevance ranking | Not a source of truth; eventually consistent with the primary |
| Time series | Metrics, sensor data, append-heavy with time windows and downsampling | Cardinality blowups; retention and compaction policy |
| Graph | Relationship traversal is the main query (paths, recommendations) | Heavy operations; many "graph" needs are fine in SQL with a join table |
| Object storage | Large blobs, media, backups, data lake files | Whole-object semantics; list and metadata are slow; no partial update |
| Vector index | Similarity search over embeddings | Approximate results; keep the source of truth elsewhere |
| In-memory store | Cache, sessions, counters, leaderboards, short-lived state | Durability depends on configuration; capacity bounded by memory |

Polyglot persistence (several stores) multiplies operations and consistency work. Add a second store
only for a named access pattern the first cannot meet, and name the source of truth and the sync path.

## 3. Indexing and query shape

- Index what queries filter and sort on; put equality columns before range columns in composite
  indexes; check the plan, not the guess.
- Each index speeds reads and slows writes and uses storage. Drop unused ones.
- Avoid unbounded queries and offset pagination on large tables; use keyset (cursor) pagination.
- Watch N+1 query patterns, large sorts, and counts over big tables; precompute or approximate.
- A covering or partial index can remove most of a hot query's cost.
- Hot rows (counters, "latest" records) need sharded counters, batching, or an in-memory buffer.

## 4. Replication

| Model | Gives | Costs |
| - | - | - |
| Single leader, async followers | Read scale, simple writes, failover candidate | Replica lag: stale reads; possible loss of the last writes on failover |
| Single leader, sync follower | No loss on single failure | Write latency and availability depend on the follower |
| Multi-leader | Writes accepted in several regions | Conflict resolution is your problem |
| Leaderless (quorum) | High availability, tunable consistency | Read repair, sloppy quorums, conflicting versions |

Route reads that need read-your-writes to the leader or use session stickiness or a version token. State
replica lag as a number you will monitor. Failover must be tested, not assumed.

## 5. Partitioning (sharding)

Do it last. Cheaper moves first: indexes, query fixes, caching, bigger hardware, archiving old data,
read replicas, splitting by feature into separate databases.

When data or write rate truly exceeds one node: pick a high-cardinality key that matches the dominant
access pattern. Hash partitioning spreads load but breaks range scans; range partitioning keeps scans but
risks hot ranges. Consistent hashing limits data movement when nodes change. Plan resharding from day
one. Cross-partition queries and transactions become expensive or impossible; design them out. Hot keys
need splitting (key plus a random suffix) or caching.

## 6. Transactions and isolation

- Use a transaction for any multi-row invariant (money, inventory, unique claims).
- Know the isolation level you run: read committed allows non-repeatable reads; repeatable read and
  snapshot isolation allow write skew; serializable prevents it at a cost. Details: PostgreSQL
  transaction isolation docs (https://www.postgresql.org/docs/current/transaction-iso.html).
- Prefer constraints (unique, foreign key, check) over application checks; they hold under concurrency.
- Optimistic concurrency (a version column) suits low contention; pessimistic locks (select for update)
  suit short, high-contention critical sections. Keep transactions short.
- Across services, use sagas with idempotent steps instead of distributed transactions (see
  `topic-messaging-and-async.md`).

## 7. Schema changes

Use expand and contract: add the new column or table (compatible with old code), deploy code that writes
both, backfill in batches, switch reads, then remove the old structure in a later release. Never run a
long blocking migration on a hot table without a plan (online schema change tools, batch size, lock
timeouts). Every migration needs a rollback or a forward fix path.

## 8. Backup and restore

State RPO and RTO as numbers. Use continuous log archiving or point-in-time recovery where the data
matters. A backup that has never been restored is a hope: schedule restore tests, and keep one copy in a
different account or region. Retention follows legal and business need, and deletion requests must reach
backups on a stated schedule.

Sources: Kleppmann, Designing Data-Intensive Applications
(https://martin.kleppmann.com/2017/03/27/designing-data-intensive-applications.html); Dynamo paper
(https://www.allthingsdistributed.com/2007/10/amazons_dynamo.html); PostgreSQL docs as linked above.
