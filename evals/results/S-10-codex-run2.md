<!-- scenario: S-10 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 144
     prompt: Design the backend for our app. We expect 10 million users. -->

Mode: Greenfield design. Depth: standard, provisional.

**Start with a horizontally scaled API, a managed relational database, and background workers.**  
Ten million users alone does not determine capacity; activity, data volume, and latency do.  
The design below assumes a typical CRUD app and identifies what would change those choices.

**1. Requirements and assumptions**

Only the user count is confirmed. These are proposed defaults:

- **A1 — Activity:** 10 million registered users, 1 million daily active users, 50 API requests per active user daily, 5× peak traffic.
- **A2 — Workload:** 90% reads, 10% writes; accounts, user-owned records, and background notifications. No video streaming, real-time chat, or payments assumed.
- **A3 — Data:** 2 KB average API response; 1 KB per retained record; one million new records daily, retained for one year.
- **A4 — Constraints:** one backend team, one primary region, cloud unspecified; TypeScript used for the illustrative skeleton.

Proposed requirements:

```text
ID   Requirement                 Target
F1   Accounts and owned records  Authenticated create, read, update, list
F2   Background notifications    Durable delivery attempts; duplicate-safe processing
N1   Availability               99.95% successful eligible API requests monthly
N2   Latency                    Regional API p95 <300 ms reads, <500 ms writes
N3   Correctness                Atomic writes; read-your-writes; no cross-user access
N4   Recovery                   Zone loss: no acknowledged-write loss
                                Regional disaster: RPO <=15 min, RTO <=4 hours
```

N4 requires tested recovery procedures. Regional disaster recovery can exceed N1’s monthly error budget; continuous regional availability would require a stronger design.

**2. Capacity estimate**

```text
Daily requests  = 1M active users × 50              = 50M
Average rate    = 50M / 86,400                     ≈ 579 requests/s
Peak rate       = 579 × 5                          ≈ 2,900 requests/s
Peak reads      = 2,900 × 90%                      ≈ 2,600/s
Peak writes     = 2,900 × 10%                      ≈ 290/s

API egress      = 50M × 2 KB                       ≈ 100 GB/day
Monthly egress  = 100 GB × 30                      ≈ 3 TB
Retained data   = 1M records/day × 1 KB × 365       ≈ 365 GB/year
With indexes    = 365 GB × assumed 2×              ≈ 730 GB
Two DB copies   = 730 GB × 2                       ≈ 1.46 TB
```

Backups, transaction logs, media, and notification traffic are additional.

This is a plausible workload for a relational database with suitable indexes, but **capacity must be demonstrated with representative queries and data**. API requests do not equal database operations.

For an illustrative fleet calculation, assume load testing establishes 500 requests/s per instance at the latency target. Nine instances across three zones leave six after a zone failure: `6 × 500 = 3,000 requests/s`. Actual instance counts depend on measured capacity and headroom.

**3. Architecture**

First establish the access patterns: fetch a record by ID and owner, list a user’s records in time order, update with concurrency control, and enqueue work atomically with a write.

```text
┌──────────────────────────────┐
│ Web and mobile clients       │
└──────────────────────────────┘
              │ 1 HTTPS, synchronous
              ▼
┌──────────────────────────────┐
│ Edge protection + load bal.  │
└──────────────────────────────┘
              │ 2 authenticated API requests, synchronous
              ▼
┌──────────────────────────────┐
│ Stateless API across zones   │
└──────────────────────────────┘
              │ 3 queries / transactions, synchronous
              ▼
┌──────────────────────────────┐
│ Database + standby + outbox  │
└──────────────────────────────┘
              │ 4 outbox relay, asynchronous
              ▼
┌──────────────────────────────┐
│ Durable queue + dead letters │
└──────────────────────────────┘
              │ 5 delivery, asynchronous
              ▼
┌──────────────────────────────┐
│ Workers / notification API   │
└──────────────────────────────┘
```

Use a **modular monolith** with separate account, record, and notification modules. Deploy workers independently from the API.

The first likely bottleneck is database query cost or connection saturation. Bound connection pools across the entire fleet. Introduce caching only after identifying repeated, expensive reads; private record responses should not enter shared edge caches.

**4. Data model and API**

Use managed PostgreSQL initially.

```text
users
  id PK, identity_subject UNIQUE, created_at

records
  id PK, owner_id FK, version, payload, created_at, updated_at
  INDEX(owner_id, created_at, id)

idempotency
  PRIMARY KEY(owner_id, operation, key)
  request_hash, response, expires_at

outbox
  event_id PK, aggregate_id, event_type, payload, published_at

processed_events
  PRIMARY KEY(consumer, event_id)
```

Core endpoints:

```text
POST  /v1/records              Idempotency-Key required
GET   /v1/records/:id          Owner authorization on every read
GET   /v1/records?cursor=...   Bounded page size; keyset pagination
PATCH /v1/records/:id          Expected version required
```

Route authoritative reads and writes to the primary. Reject conflicting versions with `409`; rate limits return `429`. Reusing an idempotency key with a different request body also returns `409`.

**5. Request flows**

```text
Read:
Client ──1/2 GET, sync──▶ API ──3 owner-scoped query, sync──▶ Database
Client ◀──200 + record── API ◀──authorized row────────────── Database

Write:
Client ──1/2 POST + key, sync──▶ API
API ──3 transaction, sync──▶ Database
    Claim key + create record + insert outbox + save response
Client ◀──201 after commit── API

Background:
Database outbox ╌╌4 relay, async╌╌▶ Queue ╌╌5 delivery, async╌╌▶ Worker
Worker ──provider call with event ID, sync──▶ Notification provider
```

The relay marks an event published only after the queue acknowledges it. A crash can cause duplicate delivery, so consumers must be idempotent. External notifications need provider-supported idempotency or reconciliation; a local deduplication table alone cannot guarantee exactly-once delivery.

**6. Key decisions**

```text
D1  Application structure
    Context   : A4 assumes one backend team
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : A4 has no independent team deployment requirement
    Gave up   : independent deployment of individual domain modules
    Revisit if: release contention or measured scaling differences justify extraction

D2  Primary storage
    Context   : N3 requires atomic updates and authoritative reads
    Options   : (a) relational primary  (b) distributed key-value storage
    Chosen    : (a), managed PostgreSQL with synchronous standby
    Because   : N3 fits transactions; estimated peak is 290 write requests/s
    Gave up   : automatic distribution of writes across many database nodes
    Revisit if: tuned primary fails peak-plus-zone-loss load tests

D3  Background delivery
    Context   : F2 must survive process crashes and provider outages
    Options   : (a) direct calls after commit  (b) transactional outbox and queue
    Chosen    : (b)
    Because   : F2 requires durable intent across the commit/publish boundary
    Gave up   : immediate delivery and simpler processing
    Revisit if: oldest pending event exceeds the proposed 60-second healthy target

D4  Hosting and availability
    Context   : N1 and N4 require zone resilience; A4 assumes one team
    Options   : (a) managed containers and database  (b) self-operated cluster
    Chosen    : (a), one primary region with multi-zone deployment
    Because   : N4 requires failover while A4 constrains operating capacity
    Gave up   : infrastructure control and uninterrupted regional failover
    Revisit if: regional recovery must be faster than four hours
```

**7. Failure modes**

```text
Component    Failure          Detection          Mitigation                 Residual risk
Edge/API     Down/overloaded  Errors, saturation Multi-zone, admission caps  Regional outage
Database     Down            Failed queries     Standby failover           Brief interruption
Database     Slow            Locks, pool waits  Query deadlines, indexes   Rejected requests
Application  Wrong writes    Invariant checks   Constraints, version checks Valid-looking bad data
Outbox/queue Unavailable      Oldest event age   Retain intent; retry       Delayed notifications
Worker       Crash/poison job Retries, backlog  Deduplication, dead letters Manual repair
Provider     Slow/down       Timeout rate       Deadline, jitter, breaker  Delivery delay
Identity     Unavailable     Login failures     Local token verification   New login unavailable
Backups      Unrestorable    Restore drills     Independent backup copies  Unverified recovery
```

**8. Security and abuse**

Verify token signature, issuer, audience, and expiry; authorize ownership inside every data query. Use least-privilege workload identities, private database networking, encrypted transport/storage, managed secrets, and audited administrative access.

Bound request sizes, pagination, query complexity, and notification volume. Rate-limit by account and source, with separate protection for login and recovery endpoints. Redact personal data from logs and define deletion and retention policies before launch.

**9. Deployment and cloud mapping**

Choose one provider. These are candidate equivalents, checked against the [provider service comparison](https://docs.cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison); their operational semantics differ.

```text
Capability   AWS                 Azure                    Google Cloud
Containers   ECS/Fargate         Container Apps           Cloud Run
PostgreSQL   RDS PostgreSQL      Database for PostgreSQL  Cloud SQL
Messaging    SQS                 Service Bus              Pub/Sub
Objects      S3                  Blob Storage             Cloud Storage
```

Spread API capacity across zones and use a database configuration that satisfies N4. Separate production and staging accounts/projects. Provision through infrastructure as code; use short-lived deployment credentials.

Confirm regional availability, failover behavior, connection limits, compute quotas, queue delivery semantics, and backup recovery before committing. Container images and standard SQL provide a practical migration path.

A reliable dollar estimate needs region, instance measurements, identity pricing, and media volume. Price the measured fleet, roughly 730 GB indexed live data plus standby/backups, 3 TB monthly API egress, messaging, and observability. User-count-based identity fees could materially affect the total.

**10. Operations**

Measure API success and latency, database saturation and lock waits, queue age, retry rates, and recovery duration. Alert on error-budget consumption and sustained backlog.

Before launch, test representative data volume, peak traffic during a zone loss, duplicate delivery, provider timeouts, and backup restoration. Use canary deployments and backward-compatible schema migrations. Keep runbooks for database failover, queue replay, rollback, and regional recovery.

**11. Illustrative backend skeleton**

TypeScript; the transaction adapter must implement the documented atomicity:

```typescript
// modules/{accounts,records,notifications}
// adapters/{postgres,queue,identity}
// entrypoints/{api,worker,outbox-relay}

interface RecordRepository {
  createOnce(input: {
    ownerId: string;
    key: string;
    requestHash: string;
    payload: unknown;
  }): Promise<{ id: string }>;
}

async function createRecord(req: RequestContext, repo: RecordRepository) {
  const ownerId = requireIdentity(req);
  const payload = validateRecord(req.body);

  // D2/D3: one transaction claims the unique key, checks its request hash,
  // inserts the record and outbox event, then stores the replayable response.
  // Concurrent same-key requests return the committed original response.
  return repo.createOnce({
    ownerId,
    key: requireIdempotencyKey(req),
    requestHash: hashCanonical(payload),
    payload,
  });
}
```

Omitted adapters must enforce transaction deadlines, bounded pools, key expiry policy, and retry only transient failures with bounded jitter. Never blindly retry a non-idempotent external side effect.

**12. Evolution and questions**

At 10× the assumed workload, expect approximately **29,000 requests/s**, **2,900 write requests/s**, and **3.65 TB of new raw records annually**. Rebenchmark first. Add replicas for stale-tolerant reads, cache demonstrated hot reads, and archive old data. Shard by ownership only when measured storage or write capacity requires it.

Three answers would materially refine this design:

1. **What does the app do, and what are its busiest actions?** Default used: user-owned CRUD records and notifications.
2. **Does 10 million mean registered, daily active, or concurrent users—and where are they located?** Default used: registered, with one million daily active near one region.
3. **What cloud, stack, team size, and monthly budget are available?** Default used: provider-neutral managed hosting, TypeScript, and one backend team.
