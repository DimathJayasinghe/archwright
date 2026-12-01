<!-- scenario: S-10 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 2109
     prompt: Design the backend for our app. We expect 10 million users. -->

Mode: Greenfield design. Depth: standard. Platform: cloud-neutral.

**Start with a modular backend, horizontally scaled APIs, a managed transactional database, and background workers.**
Ten million users alone does not determine capacity; activity and access patterns do.
The following is a provisional design for a conventional consumer app, with explicit assumptions.

## 1. REQUIREMENTS AND NFRS

Only the **10 million users** figure is confirmed. Proposed requirements:

- **F1:** Accounts, profiles, and user-owned records with create/read/update operations.
- **F2:** Background notifications and other slow work.
- **N1:** 99.95% monthly API availability; p95 reads below 200 ms and writes below 400 ms, measured at the service boundary.
- **N2:** Atomic writes and read-your-writes consistency for user-owned data.
- **N3:** Regional disaster recovery target: RPO ≤15 minutes, RTO ≤4 hours, subject to restore testing.

Assumptions:

- **A1:** 10 million registered users; 10% active daily; 100 API requests per active user per day.
- **A2:** 90% reads, 10% writes; peak traffic is 5× average.
- **A3:** Average response 2 KB; each write adds at most 1 KB retained for one year.
- **A4:** One small backend team, one primary region, no specified cloud or language.

Live chat, video processing, payments, recommendation feeds, and specialized regulatory requirements are outside this baseline.

## 2. NAPKIN MATH

```text
Daily active users = 10M × 10%                      = 1M
Daily requests    = 1M × 100                       = 100M
Average traffic   = 100M / 86,400                  ≈ 1,160 requests/s
Peak traffic      = 1,160 × 5                      ≈ 5,800 requests/s
Peak reads        = 5,800 × 90%                    ≈ 5,200/s
Peak writes       = 5,800 × 10%                    ≈ 580/s

Response traffic  = 100M × 2 KB                    ≈ 200 GB/day
Peak bandwidth    = 5,800 × 2 KB                   ≈ 11.6 MB/s
Annual new data   = 10M writes/day × 1 KB × 365     ≈ 3.65 TB
Two data copies   = 3.65 TB × 2                    ≈ 7.3 TB
```

Storage excludes indexes, backups, transaction logs, and media. Updates to existing records would reduce retained growth.

**Implication:** benchmark one managed relational primary before considering sharding. The likely early constraints are expensive queries, database connections, and storage growth. API instance count must come from load tests, including capacity after losing a zone.

Before selecting storage, the assumed access patterns are: retrieve a record by ID and owner, list an owner’s records by creation time, and atomically update a record plus its pending background event.

## 3. ARCHITECTURE

```text
┌────────────────────────────────┐
│ Web / mobile clients           │
└────────────────────────────────┘
       │ 1 HTTPS requests (sync)
       ▼
┌────────────────────────────────┐
│ Edge protection / load balance │
└────────────────────────────────┘
       │ 2 authenticated routes (sync)
       ▼  Private application boundary
┌────────────────────────────────┐
│ Stateless modular API replicas │
└────────────────────────────────┘
       │ 3 reads / transactions (sync)
       ▼
┌────────────────────────────────┐
│ PostgreSQL primary + standby   │
└────────────────────────────────┘
       │ 4 committed outbox events (async relay)
       ▼
┌────────────────────────────────┐
│ Managed queue + dead letters   │
└────────────────────────────────┘
       │ 5 job delivery (async)
       ▼
┌────────────────────────────────┐
│ Workers / external providers   │
└────────────────────────────────┘
```

Deploy API replicas across zones. Run workers separately so notification delays cannot exhaust API capacity.

Keep identity, profiles, records, and notifications as explicit modules in one codebase. Add caches or read replicas when measurements justify them; correctness does not depend on a cache.

## 4. DATA MODEL AND API

```text
Entity        Keys / indexes                       Purpose
User          PK id; UNIQUE identity_subject       Account identity
Record        PK id; (owner_id, created_at, id)     Ownership and cursor listing
Idempotency   PK (actor_id, route, key)             Request hash + stored response
Outbox        PK event_id; index pending events    Durable background work
Processed     PK (consumer, event_id)              Worker deduplication
```

Proposed endpoints:

- `GET /v1/me`
- `GET /v1/records?cursor=…&limit=…`
- `POST /v1/records` with `Idempotency-Key`
- `PATCH /v1/records/{id}` with an expected version

Scope queries to the authenticated owner. Use cursor pagination and bounded page sizes. Route authoritative reads to the primary; notifications are eventually consistent.

Return `409` for version conflicts or an idempotency key reused with a different payload, `429` for rate limits, and `503` for temporary unavailability.

## 5. REQUEST FLOWS

```text
Read:
Client ──1,2 GET (sync)──▶ API ──3 owner-scoped query (sync)──▶ Database
Client ◀╌200 response╌╌╌╌ API ◀╌record╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌ Database

Write:
Client ──1,2 POST + key (sync)──▶ API
API ──3 transaction: key + record + outbox (sync)──▶ Database
Client ◀╌201 only after commit╌╌ API

Background:
Database ──4 committed outbox (async relay)──▶ Queue
Queue ──5 event delivery (async)──▶ Worker
Worker ──provider request with event ID (sync)──▶ Provider
Worker ──ack after successful handling (sync)──▶ Queue
```

The relay marks an event published only after broker acknowledgement. A crash can produce duplicates, so consumers must tolerate redelivery. External effects require provider idempotency or reconciliation; a local deduplication table alone cannot guarantee exactly-once delivery.

## 6. DECISIONS

```text
D1  Modular monolith with separate workers
    Context   : Unknown product boundaries; small team (A4)
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : A4 favors one release unit; A2 does not imply independent services
    Gave up   : Independent releases and scaling of individual API modules
    Revisit if: A module dominates measured resource use or blocks team releases

D2  Managed PostgreSQL with zone redundancy
    Context   : Owner-scoped records and atomic writes (F1, N2)
    Options   : (a) relational primary  (b) partitioned key-value store
    Chosen    : (a)
    Because   : N2 needs transactions; estimated 580 writes/s warrants benchmarking
    Gave up   : Built-in horizontal write distribution
    Revisit if: Tuned primary fails peak-load tests after indexing and resizing

D3  Transactional outbox and managed queue
    Context   : Background work must survive request completion (F2)
    Options   : (a) direct provider call  (b) outbox, queue, workers
    Chosen    : (b)
    Because   : F2 includes slow dependencies outside N1 latency budgets
    Gave up   : Immediate completion; adds duplicates, delay, and queue operations
    Revisit if: Backlog misses freshness targets or consumers require retained replay

D4  One serving region with disaster recovery
    Context   : Regional recovery target N3; no global latency requirement
    Options   : (a) multi-zone plus recovery copies  (b) active-active regions
    Chosen    : (a)
    Because   : N3 permits a recovery window rather than uninterrupted regional service
    Gave up   : Availability during regional recovery
    Revisit if: Restore drills miss N3 or regional continuity becomes mandatory
```

## 7. FAILURE MODES

```text
Component    Failure          Detection          Mitigation               Residual risk
Edge         Bad routing     Synthetic probes   Config rollback          Brief outage
API          Crash/overload   Errors, saturation Replicas, admission caps Rejected requests
Database     Down/slow       Query latency, lag Failover, bounded pools  Write interruption
Database     Wrong data      Audit/invariants   Constraints, PITR        Recovery effort
Queue/relay  Unavailable     Oldest event age   Retain outbox, retry     Delayed jobs
Worker       Duplicate job   Event IDs, audits  Idempotency, dead letters External ambiguity
Identity     Down/key issue  Login/token errors Cached valid keys        New logins fail
Provider     Slow/wrong      Timeouts, receipts Bounded retry, reconcile Delayed side effects
Region       Unavailable     External probes    Restore recovery copies  N3 recovery window
```

## 8. SECURITY AND ABUSE

- **Internet → API:** TLS, validated authentication, request-size limits, and per-user/IP throttling.
- **API → data:** Ownership checks on every operation, parameterized queries, private database access, and least-privilege identities.
- **Workers → providers:** Scoped secrets, outbound deadlines, authenticated callbacks, and replay protection.
- **Operators → production:** MFA, audited access, encrypted backups, secret rotation, and tested recovery.

Keep personal data out of logs. Define retention and deletion policies before launch. Authenticated users can still abuse expensive endpoints, so enforce work and cost quotas as well as request limits.

## 9. DEPLOYMENT AND CLOUD MAPPING

Use managed container hosting and a managed database. Keep production isolated from staging, provision infrastructure as code, and cap application connections across the entire fleet.

```text
Capability   AWS                 Azure                    Google Cloud
API/workers  ECS on Fargate       Container Apps           Cloud Run
Database     RDS PostgreSQL      PostgreSQL Flexible      Cloud SQL PostgreSQL
Jobs         SQS                 Service Bus               Pub/Sub
Files*       S3                  Blob Storage              Cloud Storage
```

*Files are conditional on product requirements; use direct uploads and a CDN for large media.*

Provider documentation supports [RDS zone redundancy](https://aws.amazon.com/rds/features/multi-az/), [Azure Container Apps with PostgreSQL](https://learn.microsoft.com/en-us/azure/developer/python/tutorial-deploy-python-web-app-azure-container-apps-02), and [Cloud Run with Cloud SQL](https://docs.cloud.google.com/sql/docs/postgres/connect-run). Verify regional availability, queue semantics, quotas, and pricing before procurement.

Main cost drivers are database capacity and storage, roughly 6 TB/month of assumed response traffic, compute, and telemetry. A dollar estimate would be premature without region, workload benchmarks, and media requirements.

## 10. OPERATIONS

Measure request success and latency against N1. Proposed background target: 99% of jobs complete within 60 seconds.

Alert on error-budget consumption, database saturation, connection-pool waits, oldest outbox/queue age, and backup failures.

Before launch:

- Load-test at approximately **11,600 requests/s**, twice the assumed peak, with realistic queries and data volume.
- Test zone loss at peak load and restore a production-sized backup.
- Use canary deployments and compatible, staged schema migrations.
- Set dependency deadlines and bounded retries with jitter; retry mutations only with idempotency.

These are acceptance checks, not demonstrated capacity.

## 11. CODE SKELETON

Assuming TypeScript; illustrative interfaces, not production-ready code.

```text
src/
  identity/
  records/       routes.ts, service.ts, repository.ts
  notifications/ worker.ts
  infrastructure/db.ts, outbox-relay.ts, queue.ts
```

```ts
type CreateRecord = { title: string };
type Reply = { status: number; body: unknown };

interface Transaction {
  records: {
    insert(ownerId: string, input: CreateRecord): Promise<{ id: string }>;
  };
  outbox: {
    append(type: string, payload: unknown): Promise<void>;
  };
}

interface Store {
  // D2: key claim, request hash, effect, and response commit atomically.
  // Concurrent duplicates wait/replay; payload mismatch returns 409.
  idempotentTransaction(
    scope: { actorId: string; route: string; key: string; hash: string },
    options: { timeoutMs: number },
    work: (tx: Transaction) => Promise<Reply>
  ): Promise<Reply>;
}

async function createRecord(
  actorId: string, key: string, input: CreateRecord, db: Store
): Promise<Reply> {
  return db.idempotentTransaction(
    { actorId, route: "POST /v1/records", key, hash: canonicalHash(input) },
    { timeoutMs: 300 }, // Proposed budget; validate under load.
    async tx => {
      const record = await tx.records.insert(actorId, input);
      await tx.outbox.append("record.created", record); // D3
      return { status: 201, body: record };
    }
  );
}
```

Key schema constraints: foreign key from record to owner, unique idempotency scope, record version for conditional updates, and unique event IDs. Authentication, validation, SQL adapters, relay leases, retry scheduling, and deduplication implementation are omitted.

## 12. EVOLUTION

At **10× this workload**, expect roughly 58,000 peak requests/s and 5,800 writes/s. Rebenchmark first; then add read replicas or caching for measured read bottlenecks, archive older data, and shard only when a tuned primary cannot meet requirements.

Three answers would materially refine this design:

1. **What does the app do, and what are its three busiest actions?** Default: account-based CRUD and notifications.
2. **Does 10 million mean registered, daily active, or concurrent users?** Default: registered, with one million daily active.
3. **What cloud, team size, and monthly infrastructure budget should this fit?** Default: cloud-neutral, small team, budget unconfirmed.
