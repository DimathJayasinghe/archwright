<!-- scenario: S-10 | agent: codex | variant: skill | run: 13
     date: 2026-12-02 | exit: 0 | seconds: 143 | skill: 5428a44
     prompt: Design the backend for our app. We expect 10 million users. -->

Mode: Greenfield design. Depth: standard.

**Start with a stateless modular backend, a managed relational database, and background workers.** Ten million users alone does not justify microservices or database sharding.
The design below assumes 10 million registered users, with 1 million active each day.
The main unknown is what those users do; video, chat, commerce, and ordinary record management have very different workloads.

Follows: C4 container view, architecture decision records, transactional outbox, idempotent consumers, and SLOs.

**1. REQUIREMENTS AND NFRS**

These are proposed requirements, pending your product details:

| ID | Requirement or assumption |
|---|---|
| F1 | Sign-in, profiles, and user-owned records with create/read/update/delete operations. |
| F2 | Background notifications after relevant changes. |
| N1 | Target 99.9% monthly API availability; p95 reads below 300 ms and writes below 500 ms at the regional edge. |
| N2 | Committed writes survive a single-zone failure; regional recovery targets: RPO ≤15 minutes, RTO ≤4 hours. |
| N3 | Every operation enforces account and object permissions. |
| A1 | 10M registered users; 10% active daily; 50 API requests per active user per day. |
| A2 | Peak traffic is 5× average; 90% reads, 10% writes. |
| A3 | Each write adds 1 KB retained for one year; indexes add approximately 100%. |
| A4 | One primary geography, a small engineering team, and no existing cloud constraint. |

Payments, live chat, video processing, recommendation feeds, and specialized regulatory requirements are outside this provisional scope.

Before choosing storage, the assumed access patterns are: look up a user, fetch a record by ID, list an owner’s records by time, and update one record atomically.

**2. NAPKIN MATH**

| Estimate | Arithmetic | Design implication |
|---|---|---|
| Daily requests | 10M × 10% × 50 = **50M/day** | Registered users are not concurrent users. |
| Average traffic | 50M ÷ 86,400 ≈ **579 requests/s** | Moderate baseline load. |
| Peak traffic | 579 × 5 ≈ **2,900 requests/s** | Horizontally scale API instances. |
| Peak reads/writes | 2,900 × 90% / 10% ≈ **2,600 reads/s, 290 writes/s** | Benchmark one relational writer before sharding. |
| Annual logical growth | 5M writes/day × 1 KB × 365 ≈ **1.8 TB/year** | Retention and data lifecycle matter early. |
| Indexed, replicated storage | 1.8 TB × 2 for indexes × 2 copies ≈ **7.3 TB** | Excludes backups, logs, and operating headroom. |
| API egress | 50M × assumed 2 KB response ≈ **100 GB/day** | About 3 TB/month, excluding media. |

The storage estimate deliberately assumes every write adds data. An update-heavy app could retain much less.

Illustrative compute sizing: if testing establishes **500 requests/s per instance** at the latency target, operating at 70% gives 350 requests/s per instance. To survive losing one of three zones:

`ceil(2,900 ÷ (350 × 2/3)) = 13`, rounded to **15 instances across three zones**.

That is a sizing example, not a measured requirement.

**3. ARCHITECTURE**

```text
Clients
  |
  +-- HTTPS static assets --> CDN --> Object storage
  |
  +-- HTTPS API --> Edge protection / load balancer
                          |
                          v
                   Stateless API replicas
                   Accounts | Records | Notifications
                          |
                          | synchronous SQL, bounded connection pools
                          v
                   Relational primary <== sync ==> Standby
                   Records + transactional outbox
                          |
                          | asynchronous outbox polling
                          v
                    Relay --> Durable queue --> Workers
                                                  |
                                                  +--> Notification provider
```

Run API replicas across zones. Deploy API and workers separately from the same codebase so slow background work cannot consume request-serving capacity.

Keep ordinary reads on the primary initially. Add a cache or read replica when measurements justify it; neither is required solely by the user count.

**4. DATA MODEL AND API**

| Entity | Keys and access |
|---|---|
| `users` | Primary key `id`; unique authentication subject. |
| `records` | Primary key `id`; `owner_id`, `version`, timestamps, domain fields. Index `(owner_id, created_at, id)` for pagination. |
| `idempotency` | Unique `(owner_id, operation, key)`; stores request hash and result. Proposed retention: 24 hours. |
| `outbox` | Unique event ID, entity ID, version, payload, delivery state. Index pending work. |

Use explicit domain tables once the app’s purpose is known; `records` is a placeholder.

```text
GET    /v1/me
POST   /v1/records                Idempotency-Key; returns 201
GET    /v1/records/{id}           owner-scoped lookup
GET    /v1/records?cursor=...     bounded keyset pagination
PATCH  /v1/records/{id}           expected version; conflict returns 409
DELETE /v1/records/{id}           retry-safe deletion
```

Use primary reads for read-after-write consistency. Use version-checked updates to prevent lost changes. Multi-row business invariants need explicit transactional locking or stronger isolation.

Return consistent problem-detail errors, with `429` and `Retry-After` for throttling.

**5. REQUEST FLOWS**

```text
Read:
Client -> API: authenticated request
API -> API: validate identity and permissions
API -> Database: indexed query constrained by owner
Database -> API -> Client: authorized result
```

```text
Write:
Client -> API: request + idempotency key
API -> Database: begin transaction
API -> Database: claim unique key; verify request hash
API -> Database: change record + insert outbox event + save result
API -> Database: commit
API -> Client: committed result

Relay -> Database: claim pending outbox entries
Relay -> Queue: publish event; await acknowledgement
Relay -> Database: mark published
Worker -> Queue: consume, perform retry-safe effect, acknowledge
```

A crash after publishing can produce duplicate delivery. Workers deduplicate by event ID; external notification calls use provider idempotency where supported. Otherwise, occasional duplicate notifications remain a stated limitation.

**6. DECISIONS**

```text
D1  Application structure
    Context   : A4 assumes a small team; peak is about 2,900 requests/s.
    Options   : (a) modular monolith  (b) independently deployed microservices
    Chosen    : (a), with separately scaled workers.
    Because   : A4 benefits from one transactional boundary and fewer operational dependencies.
    Gave up   : independent deployment of every business module.
    Revisit if: a module needs >5x the scaling of others or teams repeatedly block releases.

D2  Primary database
    Context   : owner-scoped queries, atomic updates, about 290 peak writes/s.
    Options   : (a) managed PostgreSQL  (b) partitioned key-value database
    Chosen    : (a), with a synchronous standby.
    Because   : F1 needs indexed lists and transactions; no measured sharding trigger exists.
    Gave up   : transparent horizontal write scaling.
    Revisit if: tuned representative load tests miss N1 at twice forecast peak.

D3  Background work
    Context   : F2 requires notifications after committed changes.
    Options   : (a) call provider during request  (b) transactional outbox and queue
    Chosen    : (b).
    Because   : provider delays must not consume N1's write-latency budget.
    Gave up   : immediate delivery; introduced retries, deduplication, and backlog operations.
    Revisit if: oldest pending work exceeds the proposed 60-second delivery target.

D4  Geographic deployment
    Context   : A4 assumes one primary geography; N2 permits regional recovery.
    Options   : (a) one region, multiple zones  (b) active-active regions
    Chosen    : (a), with separate-region recovery copies.
    Because   : N2 permits a recovery interval without cross-region write coordination.
    Gave up   : uninterrupted operation during regional failure.
    Revisit if: required regional RTO falls below 4 hours or remote latency misses N1.
```

**7. FAILURE MODES**

This is a proposed resilience plan; none of these drills has been performed.

| Component | Redundancy or failure behavior | Required validation |
|---|---|---|
| Edge/load balancer | Managed redundant service; provider remains a shared dependency. | External probes and routing tests. |
| API | Multiple replicas across three zones. | Remove one zone at peak traffic. |
| Database | Primary plus synchronous standby; failover temporarily interrupts requests. | Failover and reconnect drill. |
| Relay/workers | Multiple workers with leases and duplicate-safe processing. | Kill a worker during processing. |
| Queue | Managed durable queue; outbox retains unpublished events. | Queue outage and replay drill. |
| Identity provider | New sign-ins depend on provider; validate existing tokens locally where appropriate. | Provider outage/key-rotation test. |
| Notification provider | Single provider; delayed delivery is a proposed accepted risk for F2. | Timeout and backlog drain test. |
| Region | Single active region; regional downtime is a proposed accepted risk under N2. | Restore into another region. |
| Operations | Avoid one-person recovery dependency. | A second engineer executes the runbook. |

Other critical cases:

- **E1: Client retries after a timeout:** return the stored idempotent result; reject reuse with different input.
- **E2: Concurrent edits:** conditional version updates prevent silent overwrites.
- **E3: Traffic spikes:** bound database connections, queues, request sizes, and concurrency; shed excess work early.
- **E4: Bad deployment:** canary rollout and backward-compatible schema changes support rollback.

Every remote call needs a deadline. Retry only safe operations, with bounded exponential backoff and jitter at one layer.

**8. SECURITY AND ABUSE**

Use standard OpenID Connect sign-in, server-side object authorization, parameterized queries, TLS, encryption at rest, workload identities, and a secrets manager. Keep the database private.

Apply per-account and per-IP limits, protect account recovery, redact sensitive logs, and audit administrative actions. If uploads enter scope, use private object storage, short-lived upload URLs, size/type limits, scanning, and orphan cleanup.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use managed containers and managed PostgreSQL. Candidate mappings:

| Role | AWS | Azure | Google Cloud |
|---|---|---|---|
| API/workers | ECS/Fargate | Container Apps | Cloud Run |
| Database | RDS PostgreSQL | Azure Database for PostgreSQL | Cloud SQL for PostgreSQL |
| Queue | SQS | Service Bus | Pub/Sub |
| Objects | S3 | Blob Storage | Cloud Storage |

These are candidates, not identical configurations. AWS documents synchronous cross-zone standby replication for RDS; Azure and Google document managed application/container hosting. Validate regional availability, quotas, worker execution behavior, and recovery features before selection. [AWS RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html), [Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/overview), [Cloud Run](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run).

| Data | Protection | Recovery target |
|---|---|---|
| Database and outbox | Point-in-time recovery; isolated immutable backups; cross-region recovery copy. | Regional RPO ≤15 min, RTO ≤4 h, subject to demonstrated replication and restore performance. |
| Infrastructure/configuration | Version control and infrastructure as code. | Rebuild within the same recovery window. |
| Queue | Durable delivery; retained events support controlled replay. | Recover without silently losing committed work. |

Replication does not replace backups. Test restores at the projected data size.

Major cost drivers will be database storage/I/O, replica capacity, compute, egress, backups, and telemetry. A credible monthly quote requires a region, retention policy, and measured resource demand.

**10. OPERATIONS**

Measure request success, latency, database saturation, lock waits, connection usage, outbox age, queue age, and notification failures.

A 99.9% availability target permits approximately `30 × 24 × 60 × 0.001 = 43.2 minutes` of unavailability per 30-day month. Alert on error-budget consumption and sustained latency violations.

Before launch, require:

- Representative peak-load and prolonged-load tests.
- Authorization, transaction, retry, and API contract tests.
- Database failover, zone-loss, queue-outage, and backup-restore drills.
- Canary deployments with automated rollback; expand-and-contract migrations.

**11. CODE SKELETON**

Framework-neutral pseudocode; the stack is still unspecified:

```python
def create_record(actor, request, key):
    validate(request)
    authorize_create(actor, request)               # N3

    with database.transaction():                   # D2
        claim = idempotency.claim_unique(
            actor.id, "create_record", key, hash_request(request)
        )
        # Concurrent claims serialize; mismatched request hashes are rejected.
        if claim.completed:
            return claim.response

        record = records.insert(owner_id=actor.id, data=request)
        outbox.insert(event_id=new_id(), record_id=record.id)  # D3
        response = created(record)
        claim.complete(response)

    return response                                # Only after successful commit
```

**12. EVOLUTION**

At **10× this workload**, expect roughly **29,000 peak requests/s, 2,900 writes/s, and 18 TB/year of logical growth** under the same assumptions. Database I/O, retention, and expensive queries are likely pressure points.

First optimize queries and retention; then add replicas for stale-tolerant reads and caching for demonstrated hot data. Partition large tables for maintenance where useful. Shard only when measured writer capacity requires it. Split services when ownership or independent scaling warrants the operational cost.

Three answers would materially refine this design:

1. **What does the app do, and what are its three busiest user actions?** Default used: accounts, user-owned records, notifications.
2. **Does 10 million mean registered, daily active, or simultaneously connected users—and where are they located?** Default used: registered, 1M daily active, one primary geography.
3. **What cloud, stack, team size, and monthly budget should constrain the design?** Default used: cloud-neutral, small team, managed services; budget unspecified.
