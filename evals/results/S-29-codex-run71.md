<!-- scenario: S-29 | agent: codex | variant: skill | run: 71
     date: 2026-12-26 | exit: 0 | seconds: 106 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 71, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 105.6, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:56:08Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard.

SUMMARY
- Accept uploads directly into private object storage; keep metadata and workflow state in
  PostgreSQL.
- Use an at-least-once queue and idempotent workers for scanning, EXIF removal, thumbnails,
  and push notifications.
- Run the API and workers from one Node.js codebase. Keep the deployable units coarse for a
  three-engineer team.

Follows: modular monolith, transactional outbox, at-least-once delivery with idempotent
consumers, least privilege, and 3-2-1 backups.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type    Requirement                                  Target or measure
F1  func    Upload a photo and track its processing      API returns upload URL quickly
F2  func    Scan, strip EXIF, and create thumbnails      Photo visible only after clean result
F3  func    Notify user when processing finishes         Push sent after ready state
N1  scale   Handle normal traffic and holiday bursts     50,000/day; 10x peak assumption
N2  durab   Avoid losing acknowledged uploads             Object stored before upload accepted
N3  team    Use existing team skills and stack            Node.js and PostgreSQL
N4  avail   Upload and status API availability            Assumed 99.9% monthly
```

Non-goals: photo editing, sharing, face recognition, and real-time progress streaming.

Assumptions:

- A1: The 10x burst is sustained for a day: 500,000 photos/day.
- A2: Each upload is 5 MB on average; maximum upload size is enforced separately.
- A3: Retention is five years. Keep a sanitized full-size image and thumbnails.
- A4: Upload success means the object reached storage and the API recorded it. Processing can
  remain pending during a queue or provider outage.
- A5: A clean photo is scanned before it is made available. The raw upload is quarantined until
  scan and sanitization finish.
- A6: Push delivery is best effort through APNs/FCM; the app can also read processing status.

## 2. NAPKIN MATH

```text
photos/day       : 50,000 normal; 50,000 x 10 = 500,000 burst (A1)
average rate     : 50,000 / 86,400 = 0.58 photos/s
burst rate       : 500,000 / 86,400 = 5.79 photos/s
upload bandwidth : 5.79 x 5 MB = 29 MB/s average during burst
                   allow headroom for synchronized clients and multipart overhead
daily raw bytes  : 50,000 x 5 MB = 250 GB/day
yearly raw bytes : 250 GB x 365 = 91.25 TB/year
five-year raw    : 250 GB x 365 x 5 = 456.25 TB, before replicas and versions
pipeline work    : 3 stages x 5.79 = about 17.4 stage attempts/s in burst
```

The average request count is modest. The forcing numbers are media bytes and burst ingress:
do not proxy photo bodies through Node or PostgreSQL. Object storage and queue-backed workers
absorb the load. Storage cost depends on retention, thumbnails, replicas, and object versions;
calculate against the chosen provider.

## 3. ARCHITECTURE

```text
 Mobile app
    │ 1 create upload session
    ▼
┌─────────────────────────────────────────────┐
│ Node.js API + PostgreSQL                    │
│ albums, photo state, idempotency, outbox    │
└──────┬───────────────────────▲──────────────┘
       │ 2 signed upload URL    │ 5 status
       ▼                        │
┌──────────────────┐            │
│ Private object   │            │
│ storage: raw     │            │
└──────┬───────────┘            │
       │ 3 object-created event │
       ▼                        │
┌──────────────────┐   ┌───────────────┐
│ Managed queue    │──▶│ Node workers  │
│ retry + DLQ      │   │ scan, strip,  │
└──────────────────┘   │ thumbnail     │
                       └───────┬───────┘
                               │ 4 ready event via outbox
                               ▼
                       ┌───────────────┐
                       │ Push sender   │──▶ APNs / FCM
                       └───────────────┘
```

Arrow map:

```text
1  App -> API           HTTPS/JSON, sync, auth and idempotency key
2  App -> object store  HTTPS signed upload, direct bytes, resumable/multipart
3  Storage -> queue     async object-created event; reconcile missed events
4  API/outbox -> queue  async event relay; retry until accepted
5  App -> API           HTTPS/JSON status and signed download URL
6  Worker -> storage    read quarantined original; write derivatives
7  Push sender -> APNs/FCM  HTTPS, bounded retry, dedupe by photo and event
```

## 4. DATA MODEL AND API

```text
users(id, ...)
photos(id, user_id, upload_key, clean_key, status, sha256, size_bytes,
       mime_type, created_at, ready_at, failure_code)
photo_derivatives(photo_id, kind, object_key, width, height)
idempotency(user_id, key, request_hash, response, expires_at)
outbox(id, aggregate_id, event_type, payload, created_at, published_at)
processed_events(consumer, event_id, processed_at)
push_deliveries(photo_id, event_type, provider, status, attempts, sent_at)
```

Indexes: `photos(user_id, created_at desc, id desc)`, unique `photos(upload_key)`,
`photo_derivatives(photo_id, kind)`, unique `idempotency(user_id, key)`, and
`outbox(published_at, created_at)` for relay polling. Partition old photo metadata by time
only if measured table growth or maintenance makes it necessary.

Photo states:

```text
created -> uploaded -> scanning -> processing -> ready
                              └──> rejected
                  processing ──> failed (retryable or terminal)
```

API:

```text
POST /v1/photos
  Auth: user token; Idempotency-Key required
  Body: {filename, declared_type, size_bytes}
  Reply: 201 {photo_id, upload_url, expires_at}

POST /v1/photos/{id}/complete
  Auth: owner; verifies upload object exists and size is in bounds
  Reply: 202 {photo_id, status: "uploaded"}

GET /v1/photos/{id}
  Auth: owner; returns state and sanitized derivative availability

GET /v1/photos/{id}/download
  Auth: owner; returns short-lived signed URL only when ready
```

The upload URL is short lived and scoped to one generated object key. `complete` is safe to
retry. The storage event can also start processing; both paths use the same idempotent
`photo.uploaded` event keyed by `photo_id`.

## 5. REQUEST FLOWS

Upload:

```text
App                 API + PostgreSQL      Object storage
 │── POST /photos ─────▶│                       │
 │                      │── insert created +   │
 │                      │   outbox (txn)       │
 │                      │── sign scoped URL ──▶│
 │◀─ 201 URL ───────────│                       │
 │──────────────────── PUT photo bytes ────────▶│
 │── POST /complete ───▶│── HEAD object ──────▶│
 │◀─ 202 uploaded ──────│                       │
```

Processing and notification:

```text
Object storage     Queue       Worker        PostgreSQL       Push provider
      │               │           │               │                 │
      │─ event ──────▶│           │               │                 │
      │               │─ claim ──▶│               │                 │
      │               │           │─ state check ▶│                 │
      │               │           │◀──────────────│                 │
      │◀─ read raw ────────────────────────────────│                 │
      │◀─ write clean + thumbnails ────────────────│                 │
      │               │           │─ ready +      │                 │
      │               │           │  outbox txn ─▶│                 │
      │               │           │               │─ event ────────▶│
      │               │           │               │◀─ result ───────│
      │               │◀─ ack ────│               │                 │
```

Worker order: validate actual file type and dimensions, virus scan raw object, reject infected
or invalid input, strip EXIF, create thumbnail variants from sanitized pixels, write immutable
derivative keys, and atomically set `ready` plus a `photo.ready` outbox row. The push sender
processes that event independently. Users see only `ready` objects.

## 6. DECISIONS

```text
D1  Photo bytes go directly to object storage
    Context   : 29 MB/s average burst ingress and 456 TB five-year raw retention (A1-A3)
    Options   : (a) stream through Node API  (b) signed direct upload
    Chosen    : (b)
    Because   : direct upload keeps large bytes off the API fleet and database path
    Gave up   : API cannot inspect bytes during upload; it validates object after upload
    Revisit if: clients cannot use signed uploads or an upload gateway is required

D2  One modular Node.js codebase, API and worker processes
    Context   : three engineers, existing Node.js and PostgreSQL (N3)
    Options   : (a) separate microservices per stage  (b) modular monolith plus workers
    Chosen    : (b)
    Because   : 17.4 stage attempts/s burst does not require independent service teams
    Gave up   : worker and API releases share code; modules need clear boundaries
    Revisit if: one stage needs a different runtime or sustained independent scaling

D3  Managed work queue, not a replayable event log
    Context   : asynchronous media jobs, retries, and a 10x holiday burst (N1)
    Options   : (a) managed queue  (b) Kafka-style retained stream
    Chosen    : (a)
    Because   : jobs need durable delivery and retry; no current requirement needs replay
    Gave up   : queue-specific semantics and limited long-term event history
    Revisit if: multiple consumers require independent replay or audit history

D4  PostgreSQL transaction plus outbox for state and events
    Context   : photo state must not diverge from queued work (N2)
    Options   : (a) dual write DB and queue  (b) transactional outbox relay
    Chosen    : (b)
    Because   : one SQL transaction stores state and its event; relay retries publication
    Gave up   : outbox polling and cleanup add database work
    Revisit if: measured relay delay or outbox volume becomes a database bottleneck

D5  At-least-once delivery with idempotent stages
    Context   : workers and providers can time out after performing work (F2, F3)
    Options   : (a) at-most-once, risk lost work  (b) retry and deduplicate
    Chosen    : (b)
    Because   : duplicate jobs are safer than silently missing a scan or notification
    Gave up   : duplicate attempts and possible duplicate push at provider boundary
    Revisit if: provider-supported idempotency or product delivery guarantees change
```

## 7. FAILURE MODES

```text
Component        Copies / zones     Effect                         Fix or accepted risk
API              2+ / 2             Upload session unavailable     Load balance; stateless
PostgreSQL       primary + standby  Metadata writes pause           Managed failover; restore drill
Object storage   managed regional   Upload or derivative unavailable Versioning; retry
Queue            managed regional   Processing delayed              Durable queue; age alerts
Workers          2+ / 2             Backlog grows                   Scale on oldest age
APNs / FCM        external provider  Push delayed or lost             Retry; app status remains
Region            1                  Whole app unavailable            Accepted at 99.9% assumption
On-call coverage  3 engineers        Slow incident response           Runbooks; rotate ownership
```

Failure handling:

```text
Failure                  Detection                 Handling
Duplicate event          Duplicate metric          Idempotency key; skip completed stage
Worker crash             Queue age / visibility     Retry with backoff and jitter
Poison image             DLQ count                  Cap attempts; mark failed; alert
Queue outage             Outbox age                 Keep outbox; replay relay after recovery
Partial derivative write Orphan object sweep        Immutable keys; publish ready only at end
Push timeout             Delivery backlog           Retry; dedupe where provider supports it
Lost storage event       Reconciliation scan        Find uploaded rows missing a job
DB failover              Connection and lag alerts  Reconnect with bounded retry
```

Target 99.9% allows `(100 - 99.9)% x 30 days = 43.2 minutes` downtime per month. The
region is an accepted single point of failure; multi-region recovery is not included in that
availability target.

## 8. SECURITY AND ABUSE

Require authenticated ownership checks, TLS, encrypted storage, private buckets, scoped signed
URLs, upload size and dimension limits, content sniffing, virus scanning, rate limits, and
short-lived worker credentials. Never trust filename or declared MIME type. Block public access
to raw uploads and derivatives. Keep raw uploads quarantined; delete them after successful
processing unless product policy requires originals. Avoid logging signed URLs or EXIF content.

## 9. DEPLOYMENT AND CLOUD MAPPING

Use managed PostgreSQL, private object storage, managed queue, and containerized Node API and
worker deployments across two zones. A CDN can serve private derivatives only with signed
access and cache policy; add it when geography or egress measurements justify it. Verify
provider quotas, failover behavior, data residency, and current prices before selection.

```text
Capability       AWS                 Azure                     Google Cloud
API / workers    ECS Fargate         Container Apps            Cloud Run
PostgreSQL       RDS PostgreSQL      Azure Database for PG     Cloud SQL PostgreSQL
Object storage   S3                  Blob Storage              Cloud Storage
Queue            SQS                 Service Bus queue         Cloud Tasks
Push             SNS/mobile or       Notification Hubs         Firebase Cloud Messaging
                 direct APNs/FCM
Secrets          Secrets Manager     Key Vault                 Secret Manager
```

Data protection:

```text
Data             Store             Backup / copy                  RPO       RTO    Verify
Metadata         PostgreSQL        PITR + separate-account backup  5 min     1 h    Restore
Photos           Object storage    Versioning + cross-account copy 1 h       4 h    Sample
Outbox / jobs    PostgreSQL/queue  DB PITR; queue can be rebuilt    5 min     1 h    Replay
Config           Version control   Remote + infrastructure as code 0         2 h    Rebuild
```

Use an immutable backup copy in a separate account. Queue messages are recoverable from
unpublished outbox rows and photo state. Confirm object replication and database backup targets
against the selected provider’s current documentation.

## 10. OPERATIONS

```text
SLIs       : upload session success, upload completion, ready latency, push result
SLOs       : API 99.9% monthly assumed; set ready-time objective after product input
Alerts     : oldest queue age, outbox age, DLQ count, worker failure rate, DB connections,
             storage growth, upload rejection rate
Scaling    : worker concurrency from queue age and oldest-job latency; cap DB connections
Rollout    : rolling deploy; expand-and-contract DB migrations; canary worker version
Runbooks   : queue outage, DB failover, infected-image spike, orphan cleanup, provider outage
```

## 11. CODE SKELETON

```text
src/
  api/photos.ts            create session, complete upload, status, download
  domain/photo-state.ts    allowed transitions and ownership rules
  workers/scan.ts          scan quarantined object
  workers/process.ts       strip metadata and create derivatives
  workers/push.ts          send photo.ready notification
  infra/postgres.ts        transaction and query adapters
  infra/object-store.ts    signed upload and derivative operations
  infra/queue.ts           publish, receive, retry, dead-letter
  infra/outbox-relay.ts    publish committed outbox rows
```

Event envelope:

```json
{
  "id": "uuid",
  "type": "photo.uploaded.v1",
  "photo_id": "uuid",
  "occurred_at": "UTC timestamp",
  "object_key": "generated key",
  "schema_version": 1
}
```

Each consumer claims `(consumer, event_id)` in PostgreSQL with a unique constraint. A completed
stage is a no-op on redelivery. Derivative keys include the photo ID and processor version.
The worker commits `ready` and `photo.ready` together; the push sender records delivery attempts
using `(photo_id, event_type, provider)` as its dedupe key.

## 12. EVOLUTION

At 10x sustained load, the modeled burst is 5.79 photos/s and about 29 MB/s average ingress.
Scale worker concurrency and queue capacity first; keep an eye on storage bandwidth, DB
connections, and queue age. If one processing stage is the bottleneck, scale that worker pool
independently while retaining the shared event contracts.

Revisit this design if the product requires multi-region recovery, guaranteed push delivery,
original-file retention, or a strict ready-time SLO. Those choices materially change storage,
recovery, and workflow requirements.
