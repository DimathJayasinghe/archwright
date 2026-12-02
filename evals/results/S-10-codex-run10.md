<!-- scenario: S-10 | agent: codex | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 133 | skill: 394033f
     prompt: Design the backend for our app. We expect 10 million users. -->

Mode: Greenfield design. Depth: standard. Platform: cloud-neutral.

**Start with a stateless modular backend, a managed relational database, and background workers.**  
Under the assumptions below, 10 million users translates to roughly 3,000 peak API requests/second.  
The main uncertainties are what the app does, how often people use it, and how much data it retains.

**1. REQUIREMENTS AND NFRS**

This is a provisional design for an app with accounts and user-owned records.

```text
ID  Proposed requirement
F1  Sign in; create, read, update, and delete user-owned records.
F2  List a user's records, newest first, with pagination.
F3  Perform slow background tasks without delaying interactive requests.
N1  Core API: 99.95% monthly availability; p95 latency below 300 ms.
N2  Acknowledged writes survive an availability-zone failure.
N3  Enforce ownership on every operation; encrypt personal data.
N4  Regional disaster recovery: target RPO <= 15 minutes, RTO <= 4 hours.
```

All targets require validation; they are not guarantees inferred from the architecture.

Assumptions:

- **A1:** 10 million registered users; 10% active daily.
- **A2:** 50 API requests per active user per day; 90% reads; peak traffic 5× average.
- **A3:** 10 million profiles at 2 KB each; 100 million retained business records at 1 KB each. Budget another 100% for indexes and overhead.
- **A4:** Average API response is 5 KB; large media is outside this estimate.
- **A5:** One product team, one primary region, managed infrastructure, no chosen stack.
- **A6:** Background jobs can normally finish within 60 seconds.

Non-goals for this baseline: live chat, global social feeds, payments, video delivery, and active-active regional writes. Each would introduce additional requirements.

**2. NAPKIN MATH**

```text
Daily active users = 10M x 10%                     = 1M
Requests/day       = 1M x 50                      = 50M
Average throughput = 50M / 86,400                 = 579 requests/s
Peak throughput    = 579 x 5                      = 2,894 requests/s
Peak reads         = 2,894 x 90%                  = 2,604/s
Peak writes        = 2,894 x 10%                  = 289/s

Logical data       = 10M x 2 KB + 100M x 1 KB      = 120 GB
With overhead      = 120 GB x 2                   = 240 GB
Primary + standby  = 240 GB x 2                   = 480 GB, before backups

API response bytes = 50M x 5 KB                   = 250 GB/day
Peak bandwidth     = 2,894 x 5 KB                 = 14.5 MB/s
```

These numbers justify testing a single relational primary with indexed queries before introducing sharding. Request counts are not database query counts: expensive joins or multiple queries per request could change the result.

Retention is especially important. At 5 million writes/day, if every write creates a retained 1 KB row, growth is **1.8 TB/year before indexes, replicas, and backups**. The assumed 100 million records therefore requires substantial updates, deletion, or archival.

For API sizing, suppose a benchmark demonstrates 500 requests/s per instance at the latency target. At 60% utilization, surviving loss of one of three equally populated zones requires:

`ceil(2,894 / (500 × 0.6 × 2/3)) = 15 instances`.

That is an illustrative capacity calculation, not a measured fleet recommendation.

**3. ARCHITECTURE**

The access patterns driving this design are account lookup, record lookup by owner and ID, chronological owner lists, and atomic record changes with background-job creation.

```text
┌───────────────────────────────────┐
│ Client                            │
└─────────────────┬─────────────────┘
                  │ 1 HTTPS (sync)
                  ▼
┌───────────────────────────────────┐
│ Edge protection and load balancer │
└─────────────────┬─────────────────┘
                  │ 2 request (sync)
                  ▼
┌───────────────────────────────────┐
│ Stateless API                     │
│ modular monolith                  │
└─────────────────┬─────────────────┘
                  │ 3 SQL (sync)
                  ▼
┌───────────────────────────────────┐
│ Database                          │
│ primary and standby; outbox       │
└─────────────────┬─────────────────┘
                  │ 4 polling by relay (async workflow)
                  ▼
┌───────────────────────────────────┐
│ Outbox relay                      │
└─────────────────┬─────────────────┘
                  │ 5 publish (async)
                  ▼
┌───────────────────────────────────┐
│ Managed queue                     │
└─────────────────┬─────────────────┘
                  │ 6 delivery (async)
                  ▼
┌───────────────────────────────────┐
│ Workers                           │
└───────────────────────────────────┘
```

Run API instances across zones and scale workers separately. Keep identity, records, and jobs as modules with explicit interfaces.

If files are part of the product, add private object storage with signed uploads and downloads; serve public assets through a CDN. File bytes should bypass API servers.

**4. DATA MODEL AND API**

Use PostgreSQL as the initial implementation candidate.

```text
Entity       Key / index                         Purpose
users        PK(id), UNIQUE(identity_subject)   Account lookup
records      PK(id)                             Business record
             INDEX(owner_id, created_at, id)     Owner list and cursor pagination
idempotency  PK(user_id, operation, key)         Request hash and stored response
outbox       PK(event_id), pending index        Durable jobs awaiting publication
processed    PK(consumer, event_id)             Duplicate-event suppression
```

```text
GET    /v1/me
POST   /v1/records                 Idempotency-Key required
GET    /v1/records?cursor=...
GET    /v1/records/{id}
PATCH  /v1/records/{id}            Expected version required
DELETE /v1/records/{id}
```

Read from the primary initially for read-after-write consistency. Use transactions for mutations, idempotency records, and outbox inserts. Optimistic version checks prevent silently overwriting concurrent edits.

Return `409` for version conflicts or reuse of an idempotency key with different input; `429` with retry guidance for rate limits. Bound page sizes and validate cursors.

**5. REQUEST FLOWS**

```text
Read:
Client ──1/2 GET (sync)──▶ API
API    ──3 owner-scoped query (sync)──▶ Database
Client ◀──200 record (sync response)── API

Write:
Client ──1/2 POST + key (sync)──▶ API
API    ──3 transaction (sync)──▶ Database
           claim idempotency key
           insert record + outbox event + stored response
           COMMIT
Client ◀──201 after commit (sync response)── API

Background:
Relay  ──4 lease pending rows (sync SQL)──▶ Database
Relay  ──5 publish event (async delivery)──▶ Queue
Worker ◀──6 receive event (async)────────── Queue
Worker ──deduplicate + apply effect (sync transaction)──▶ Database
Worker ──ack after commit (sync)──▶ Queue
```

A relay crash after publication can cause redelivery. Workers must tolerate duplicates. External side effects require a provider-supported idempotency key or reconciliation; a local “processed” row alone cannot guarantee exactly-once delivery.

**6. DECISIONS**

```text
D1  Modular monolith
    Context   : one team and an unspecified domain (A5).
    Options   : (a) modular monolith  (b) microservices.
    Chosen    : (a), with separate worker processes.
    Because   : A5 provides no independent-team or release-isolation requirement.
    Gave up   : independent deployment of individual business modules.
    Revisit if: a module needs >5x the resources of others or teams block releases.

D2  Managed relational primary with synchronous standby
    Context   : atomic mutations and owner-scoped reads (F1, F2, N2).
    Options   : (a) PostgreSQL  (b) distributed key-value database.
    Chosen    : (a), subject to representative load testing.
    Because   : about 289 peak writes/s and 240 GB initially justify testing one primary.
    Gave up   : automatic distribution of writes across many database nodes.
    Revisit if: 2x peak tests fail after query, index, and hardware improvements.

D3  Transactional outbox and managed queue
    Context   : background work must survive API crashes (F3).
    Options   : (a) publish after database commit  (b) transactional outbox.
    Chosen    : (b).
    Because   : F3 requires closing the gap between committing data and publishing work.
    Gave up   : relay operation, duplicate handling, and asynchronous delay.
    Revisit if: oldest pending work exceeds A6's 60 seconds at sustained peak.

D4  Primary reads initially
    Context   : access patterns and cache reuse are unknown.
    Options   : (a) indexed primary reads  (b) cache or asynchronous read replicas.
    Chosen    : (a).
    Because   : 2,604 peak reads/s alone does not establish a caching requirement.
    Gave up   : read offload and potentially lower latency for repeated requests.
    Revisit if: reads exhaust database headroom; measure reuse and staleness tolerance.

D5  Single primary region, multi-zone deployment
    Context   : availability and recovery targets N1, N2, N4.
    Options   : (a) multi-zone plus disaster recovery  (b) active-active regions.
    Chosen    : (a).
    Because   : N4 permits recovery time; no global-write requirement is established.
    Gave up   : continuous operation during a regional outage.
    Revisit if: required regional RTO falls below demonstrated recovery time.
```

**7. FAILURE MODES**

```text
#   Component  Failure        Effect             Detect           Mitigate
R1  Edge       Bad routing    Requests fail      External probes  Roll back configuration
R2  API        Slow/overload  Latency rises      p95, saturation  Admission limits, scale
R3  Database   Primary loss   Writes pause       Failover probes  Standby, bounded retries
R4  Database   Slow queries   Pools fill         Query/pool time  Indexes, timeouts, caps
R5  Relay      Crash         Jobs delayed       Oldest outbox    Leases, restart, replay
R6  Queue      Unavailable   Outbox grows       Publish errors   Retain rows, storage alerts
R7  Worker     Duplicate job Repeated effects   Dedupe metrics   Atomic dedupe, stable keys
R8  Deployment Wrong data    Corruption         Invariant checks Canary, audit, repair
R9  Identity   Unavailable   New logins fail    Login probes     Local token verification*
R10 Region     Outage        Service offline    Regional probes  Restore/failover drills
```

*Existing valid tokens can continue only within their expiry and key-validation policy.

Residual risk: backups and replication do not automatically repair application corruption; regional recovery may consume the monthly availability budget.

**8. SECURITY AND ABUSE**

```text
Boundary             Controls
Internet to API      TLS, token validation, payload limits, account/IP rate limits
User to record       Server-derived identity; ownership checks in every query
API to database      Private networking, least privilege, bounded connection pools
Worker to dependency Timeouts, allowlisted destinations, scoped credentials
Operator to data     Restricted production access, audit trails, secret management
Stored personal data Encryption, minimization, deletion and retention procedures
```

For uploaded files, add size limits, quarantine, content inspection, and authorization before issuing signed access.

**9. DEPLOYMENT AND CLOUD MAPPING**

Choose one cloud. Use managed containers, a managed high-availability database, a managed queue, and infrastructure as code.

```text
Capability   AWS                  Azure                    Google Cloud
Containers   ECS/Fargate          Container Apps           Cloud Run
PostgreSQL   RDS for PostgreSQL   Azure Database for       Cloud SQL for PostgreSQL
                                 PostgreSQL
Queue        SQS                 Service Bus queues       Pub/Sub*
Files        S3                  Blob Storage             Cloud Storage
```

These are comparable service categories, not identical implementations; in particular, Pub/Sub requires adapting delivery and acknowledgement behavior. Names were cross-checked against the [provider comparison documentation](https://docs.cloud.google.com/docs/get-started/aws-azure-gcp-service-comparison).

Expose only the edge/API entry point. Keep database connectivity private, use workload identities, separate production from development, and restrict deployment credentials.

Validate regional availability, failover behavior, quotas, backup support, and pricing before selecting configurations. Cost drivers are database compute/storage, always-on API capacity, network egress, identity usage, and logs. The assumed API payload alone produces about **7.5 TB/month** before media.

**10. OPERATIONS**

Measure successful eligible requests, latency, database saturation, connection waits, oldest pending job, and recovery-point age.

The proposed 99.95% availability target allows approximately **21.6 minutes per 30-day month**. Alert on rapid error-budget consumption and on job backlog threatening the 60-second target.

Before launch:

- Load-test realistic queries and data distributions at 2× expected peak.
- Test zone loss, database failover, duplicate jobs, and queue interruption.
- Restore backups and demonstrate N4’s recovery targets.
- Canary deployments; use backward-compatible schema changes and rollback procedures.

**11. CODE SKELETON**

Assuming TypeScript; this illustrates interfaces and transaction boundaries, not production-ready code.

```text
src/
  identity/
  records/       routes.ts, service.ts, repository.ts
  jobs/          relay.ts, worker.ts
  platform/      database.ts, telemetry.ts
```

```typescript
type CreateRecord = { title: string };
type Result = { status: number; body: unknown };

interface Transaction {
  // Unique key; serialize concurrent duplicates; reject a changed request hash.
  claim(userId: string, key: string, hash: string): Promise<Result | null>;
  insertRecord(userId: string, input: CreateRecord): Promise<{ id: string }>;
  enqueue(eventId: string, type: string, payload: unknown): Promise<void>;
  complete(userId: string, key: string, result: Result): Promise<void>;
}

interface Database {
  transaction<T>(
    options: { timeoutMs: number },
    work: (tx: Transaction) => Promise<T>
  ): Promise<T>;
}

// POST /v1/records; identity and validation supplied by route middleware.
async function createRecord(
  db: Database, userId: string, key: string, input: CreateRecord
): Promise<Result> {
  return db.transaction({ timeoutMs: 200 }, async tx => {
    const prior = await tx.claim(userId, key, canonicalHash(input));
    if (prior) return prior;                            // D2: safe request retry

    const record = await tx.insertRecord(userId, input);
    await tx.enqueue(randomId(), "record.created", record); // D3: same transaction
    const result = { status: 201, body: record };
    await tx.complete(userId, key, result);
    return result;                                    // returned only after commit
  });
}
```

Implement the uniqueness constraints from section 4. The omitted adapters must enforce ownership, canonical hashing, transaction rollback, bounded retries with jitter, and queue lease expiry. Retry ambiguous writes only with the same idempotency key.

**12. EVOLUTION**

At **10× this workload**, expect roughly 29,000 peak requests/s and 2,900 writes/s. Benchmark again: add read replicas for stale-tolerant reads, caching where measured reuse warrants it, and archive cold records.

Partition large append-only tables when retention and query patterns justify it. PostgreSQL supports partition pruning and partition-based removal of old data; partitioning itself does not distribute writes across servers. See [PostgreSQL’s partitioning documentation](https://www.postgresql.org/docs/current/ddl-partitioning.html). Shard by owner only after a single primary demonstrably becomes the limiting resource.

Three answers would materially refine this design:

1. **What does the app do, and what are its three main user actions?** Default used: accounts and user-owned records.
2. **Does 10 million mean registered, daily active, or concurrent users—and by when?** Default used: registered, with 1 million daily active.
3. **What cloud, stack, team size, budget, and geographic constraints apply?** Default used: one team, managed infrastructure, one primary region.
