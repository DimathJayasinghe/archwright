<!-- scenario: S-10 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7365
     prompt: Design the backend for our app. We expect 10 million users. -->

Mode: Greenfield design. This is a provisional design for **10 million registered users**.
Start with a modular backend, a managed relational database, and background workers.
Actual traffic and app behavior—not account count alone—determine the capacity required.

**1. Requirements and assumptions.** Since the app’s features aren’t specified, I’ll assume:

- **A1 — Usage:** 1 million daily active users, 50 API requests each, peak traffic at 5× average.
- **A2 — Workload:** accounts and user-owned records; 90% reads, 10% writes. No video streaming, live chat, or recommendation feed initially.
- **A3 — Data:** 1 KB per new record, 20% of writes create records, one year of online retention; indexes and overhead double raw storage.
- **A4 — Team/platform:** one backend team, managed hosting, one primary region. Budget and stack are unspecified.

Proposed requirements to validate:

```text
ID  Requirement                         Target
F1  Sign in; create, read, update data   Ownership checked on every operation
F2  Run slow work asynchronously         99% of ordinary jobs finish within 60 seconds
N1  API availability                    99.95% successful eligible requests/month
N2  API latency within serving region   p95 reads <200 ms; writes <400 ms
N3  Correctness                         Atomic writes; read-your-writes; safe retries
N4  Recovery                            Zone failure: RPO 0 target, recovery <5 minutes
                                        Region disaster: RPO <1 hour, RTO <4 hours
```

These are proposed targets, not guarantees. Recovery needs demonstrated failover and restore tests.

**2. Capacity.** Using A1–A3:

```text
Daily requests   1M × 50                         = 50M/day
Average traffic  50M / 86,400                    ≈ 580 requests/second
Peak traffic     580 × 5                        ≈ 2,900 requests/second
Peak reads       2,900 × 90%                     ≈ 2,600/second
Peak writes      2,900 × 10%                     ≈ 290/second

New records      50M × 10% × 20%                 = 1M/day
Annual storage   1M × 365 × 1 KB × 2 overhead     ≈ 730 GB
Primary+standby  730 GB × 2                      ≈ 1.46 TB, excluding backups

API egress       50M × assumed 5 KB response      ≈ 250 GB/day
Peak bandwidth   2,900 × 5 KB                    ≈ 14.5 MB/s, excluding media
```

This warrants horizontally scaled application servers and database benchmarking. It does **not yet establish a need for database sharding**. Query complexity and transaction contention matter more than those request counts.

Before choosing storage, the assumed access patterns are: fetch a record by ID and owner, list an owner’s records by creation time, and atomically update a record with a version check.

**3. Architecture.** For those access patterns:

```text
┌──────────────────┐
│ Web/mobile client│
└────────┬─────────┘
         │ 1 HTTPS request (sync)
         ▼
┌──────────────────────────┐
│ Edge protection + ingress│
└────────┬─────────────────┘
         │ 2 routed request (sync)
         ▼
┌──────────────────────────┐    3 query/transaction (sync)   ┌────────────────────┐
│ Stateless API replicas   │───────────────────────────────▶│ Managed PostgreSQL │
│ Modular application      │                                │ Primary + standby  │
└──────────────────────────┘                                │ Data + outbox      │
                                                          └─────────┬──────────┘
                                                                    │ 4 poll (async)
                                                                    ▼
                                                          ┌────────────────────┐
                                                          │ Outbox dispatcher  │
                                                          └─────────┬──────────┘
                                                                    │ 5 publish (async)
                                                                    ▼
                                                          ┌────────────────────┐
                                                          │ Durable job queue  │
                                                          └─────────┬──────────┘
                                                                    │ 6 consume (async)
                                                                    ▼
                                                          ┌────────────────────┐
                                                          │ Background workers │
                                                          └────────────────────┘
```

Deploy the API across availability zones. Keep accounts, core records, and jobs as modules in one codebase; scale worker processes separately.

Add object storage and a CDN if uploads are required. Add a cache only after measuring repeated, expensive reads and defining acceptable staleness.

**4. Data model and API.**

```text
users         id PK, identity_subject UNIQUE, created_at
records       id PK, owner_id FK, body, version, created_at, updated_at
              INDEX (owner_id, created_at DESC, id DESC)
idempotency   actor_id, key, request_hash, response, expires_at
              PRIMARY KEY (actor_id, key)
outbox        event_id PK, type, payload, created_at, published_at
processed     consumer, event_id; PRIMARY KEY (consumer, event_id)

POST   /v1/records                 Create; requires Idempotency-Key
GET    /v1/records/:id             Authorized point lookup
GET    /v1/records?cursor=...      Owner-scoped, bounded keyset pagination
PATCH  /v1/records/:id             Conditional update using expected version
GET    /v1/jobs/:id                Background-job status
```

Read-your-writes requests go to the primary. Updates use optimistic concurrency; conflicting versions return `409`. Reusing an idempotency key with different input also returns `409`. Rate limiting returns `429` with retry guidance.

**5. Request flows.**

```text
Read:
Client → API: authenticate, authorize, validate
API → database: bounded owner-scoped query
API → client: result

Write:
Client → API: command + idempotency key
API → database: one transaction containing:
                idempotency claim + domain change + outbox event + stored response
API → client: committed result

Background work:
Dispatcher → queue: publish committed outbox event; mark published after acknowledgement
Queue → worker: deliver, possibly more than once
Worker → database: deduplicate event and commit database effects atomically
Worker → queue: acknowledge after success
```

External side effects need provider-supported idempotency or reconciliation. Queue delivery alone cannot guarantee exactly-once effects.

**6. Key decisions.**

```text
D1  Application structure
    Context   : One assumed team; domain still unspecified (A4)
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : F1 and N3 benefit from local transactions and fewer failure boundaries
    Gave up   : Independent deployment of every domain
    Revisit if: A module needs >5x the capacity of others or teams block each other's releases

D2  Primary storage
    Context   : Ownership queries, pagination, atomic updates; ~290 peak writes/s
    Options   : (a) managed PostgreSQL  (b) partitioned key-value database
    Chosen    : (a), with multi-zone availability and bounded connection pools
    Because   : F1/N3 need constraints and transactions; current estimates do not force sharding
    Gave up   : Automatic horizontal write distribution
    Revisit if: At 2x projected peak, tuned queries still breach N2 -> evaluate partitioning

D3  Slow work
    Context   : F2 jobs must survive API crashes without extending request latency
    Options   : (a) synchronous execution  (b) transactional outbox + queue
    Chosen    : (b)
    Because   : Committing the job intent with domain data prevents lost enqueue operations
    Gave up   : Immediate completion; requires duplicate handling and backlog operations
    Revisit if: Oldest job exceeds 60 seconds -> scale workers or isolate slow job classes

D4  Hosting and recovery
    Context   : N1/N4; one assumed backend team (A4)
    Options   : (a) managed containers, one region  (b) active-active regional clusters
    Chosen    : (a), multiple zones, independently retained cross-region backups
    Because   : N4 permits regional recovery rather than uninterrupted regional failover
    Gave up   : Continued service during a region outage
    Revisit if: Recovery drills miss N4 -> warm standby; near-zero RTO -> regional redesign
```

**7. Failure modes.**

```text
Failure              Detection               Mitigation                     Residual risk
Ingress unavailable  External probes          Managed redundant ingress      Provider outage
API slow/down        Latency, saturation      Deadlines, autoscale, shedding Some requests fail
Database failover    Errors, connection loss  HA failover; reconnect safely  Brief write outage
Database overload    Locks, I/O, pool waits   Query budgets; bounded pools   Load shedding
Wrong deployed logic Invariants, canary SLIs  Rollback; audited repair       Replicas copy errors
Dispatcher down      Oldest outbox age        Restart; durable backlog       Delayed jobs
Queue unavailable    Publish errors, backlog  Retain outbox; retry + jitter  Storage growth
Worker repeats job   Duplicate/event metrics  Atomic dedup; idempotent calls External ambiguity
Identity unavailable Login errors             Cached valid signing keys      New logins fail
Backup unusable      Restore drills           Independent retained copies    Recovery target miss
```

**8. Security and abuse.** Authenticate at the API and enforce object ownership inside every query or transaction. Use parameterized queries, payload limits, per-account and per-IP quotas, encryption, secret management, and least-privilege workload identities. Keep database access private. Redact personal data from telemetry; define deletion and retention rules. Audit privileged operations.

**9. Deployment.** Choose one provider; these are candidate mappings, not a multi-cloud deployment:

```text
Capability        AWS                    Azure                       Google Cloud
API/workers       ECS Fargate             Container Apps              Cloud Run
Database          RDS PostgreSQL          PostgreSQL Flexible Server  Cloud SQL PostgreSQL
Background work   SQS                     Service Bus queues          Cloud Tasks
Files, if needed  S3                      Blob Storage                Cloud Storage
```

Managed availability requires explicit configuration. AWS documents a synchronous standby for RDS Multi-AZ instances; Google documents Cloud SQL HA configurations. Azure Container Apps provides managed container hosting. [AWS documentation](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html), [Google documentation](https://docs.cloud.google.com/sql/docs/postgres/high-availability), [Azure documentation](https://learn.microsoft.com/en-us/azure/container-apps/overview).

Verify regional support, worker execution model, quotas, backup behavior, and current pricing before selecting SKUs. Main costs are database capacity, always-on compute, roughly **7.5 TB/month of assumed API egress**, backups, and telemetry. A dollar estimate needs region, resource benchmarks, and media volume.

**10. Operations.** Measure endpoint success and latency, database lock time and pool waits, oldest pending job, and restore duration. Page on rapid error-budget consumption. Use canary deployments and backward-compatible schema changes.

Before launch, test realistic queries at twice projected peak, loss of an application zone, database failover, duplicate jobs, and full backup restoration. Size the fleet to serve peak traffic after losing a zone.

**11. Code skeleton.** With no stack specified, use TypeScript; this illustrates the transaction boundary rather than production-ready implementation:

```typescript
// Modules: accounts/, records/, jobs/, infrastructure/
interface Database {
  transaction<T>(
    options: { timeoutMs: number },
    operation: (tx: Transaction) => Promise<T>
  ): Promise<T>;
}

async function createRecord(actor: Actor, input: Input, key: string) {
  validate(input);
  authorizeCreate(actor);

  return db.transaction({ timeoutMs: 300 }, async tx => {
    // D2: unique (actor_id, key); concurrent callers serialize here.
    // Existing key: verify request hash, then return the stored response.
    return tx.idempotency.execute(actor.id, key, hash(input), async () => {
      const record = await tx.records.insert(actor.id, input);
      await tx.outbox.insert("record.created", { id: record.id }); // D3
      return { status: 201, body: record };
    });
  });
}
```

The transaction adapter must atomically store the response with the domain change and outbox event. Authentication middleware, schema migrations, validation, and worker implementations remain to be built.

**12. Evolution and questions.** At 10× these assumptions, expect approximately **29,000 peak requests/second, 2,900 writes/second, and 7.3 TB of indexed annual data**. Rebenchmark first; add read replicas or targeted caching for measured read pressure, archive old records, and shard only when a single writer becomes the demonstrated constraint.

Three answers would materially refine this design:

1. What does the app do, especially its three busiest operations? **Default used:** user-owned CRUD records and background jobs.
2. Does 10 million mean registered, daily active, or simultaneous users—and where are they located? **Default used:** registered, 1 million daily active, one primary region.
3. What cloud, stack, team size, and monthly budget should this fit? **Default used:** managed hosting, TypeScript, one backend team, budget unspecified.
