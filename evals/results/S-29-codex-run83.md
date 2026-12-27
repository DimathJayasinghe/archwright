<!-- scenario: S-29 | agent: codex | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 95 | skill: 062b458
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 94.9, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:18:24Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Mode: Greenfield design. Depth: standard. Scale tier: moderate volume with a brief 10x burst.

Summary:
- Clients upload directly to private object storage; the API records ownership and upload state.
- A durable queue drives scanning and image processing; PostgreSQL stores metadata and workflow state.
- One Node.js application with separate worker processes keeps the system manageable for three engineers.

Follows: modular monolith, transactional outbox, at-least-once delivery with idempotent consumers,
private object storage, least privilege, and SLO-based operations.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type       Requirement                                   Target
 F1  functional Accept and track user photo uploads             50,000 photos/day
 F2  functional Scan, strip EXIF, create thumbnails             all accepted uploads
 F3  functional Notify the user when processing ends            success or failure
 N1  throughput Handle holiday burst                            10x normal rate
 N2  durability  Do not lose acknowledged upload metadata        durable DB and object store
 N3  security    Keep photos private; reject unsafe files         per-user access checks

Non-goals: sharing, photo editing, face recognition, and multi-region active-active.

Assumptions:
A1: 5 MB is decimal; uploads use direct resumable or multipart object-store uploads.
A2: The 10x burst lasts up to 24 hours; users can tolerate processing delays during it.
A3: “Finishes” means processing reached a terminal state: ready or rejected/failed.
A4: Push delivery is best effort through a provider; in-app status remains the source of truth.
A5: Choose a managed cloud queue and object store; provider is not specified.
A6: Retain originals until user deletion; retention and backup policy need product confirmation.
```

## 2. NAPKIN MATH

```text
Upload rate, average : 50,000 / 86,400 s = 0.58 photos/s
Upload rate, burst   : 500,000 / 86,400 s = 5.8 photos/s
Bytes/day, average   : 50,000 x 5 MB = 250 GB/day
Bytes/day, burst     : 500,000 x 5 MB = 2.5 TB/day
Ingress, burst       : 2.5 TB / 86,400 s = about 29 MB/s average
Raw storage/year     : 250 GB x 365 = about 91 TB, before replicas and thumbnails
Work per photo       : scan + transform + thumbnail + completion event; 4 logical stages
```

The average rates are modest. The burst primarily drives worker capacity and queue age. Storage grows
continuously; object lifecycle, user deletion, and backup policy matter more than database throughput.
Provision workers by measured processing time and image size, then scale them from queue age.

## 3. ARCHITECTURE

```text
 Mobile / web client
   │ 1. request upload URL
   ▼
 Node API ──────────────── PostgreSQL
   │ 2. short-lived URL      metadata, state, outbox
   │ 3. upload bytes
   ▼
 Private object storage
   │ 4. object-created event (or reconciler finds completed upload)
   ▼
 Durable work queue ─────── Node workers
   │                         │ 5. scan, decode, strip EXIF,
   │                         │    create thumbnails
   │                         ▼
   └────────────────────── Object storage
                             │
                             └── 6. update state + outbox
                                       │
                                       ▼
                                Outbox relay → Push provider
```

1. API creates an `uploading` row and returns a scoped, expiring upload URL.
2. Client uploads bytes directly, so photo traffic does not pass through Node.
3. On upload completion, an event or reconciliation job enqueues the asset.
4. Workers process stages with bounded concurrency and idempotent writes.
5. Completion state and a notification outbox record commit in the same database transaction.
6. A relay sends push messages and marks them delivered; retries may send duplicates.

## 4. DATA MODEL AND API

```text
photos(
  id UUID PK, user_id, status, source_key, original_size, checksum,
  detected_type, created_at, completed_at, failure_code, version
)
photo_outputs(photo_id, kind, object_key, width, height, checksum)
outbox(id UUID PK, aggregate_id, event_type, payload, created_at, sent_at)
push_devices(user_id, provider, token, updated_at)

Indexes:
  photos(user_id, created_at DESC, id)   user gallery, keyset pagination
  photos(status, created_at)             pending-work reconciliation
  outbox(sent_at, created_at)            unsent event relay
  photo_outputs(photo_id, kind)          unique(photo_id, kind)
```

`status`: `uploading → queued → scanning → processing → ready`; terminal alternatives are
`rejected` and `failed`. Use conditional updates on `version` or allowed prior status to reject stale
or duplicate work. Keep object keys private and opaque. PostgreSQL stores metadata, never photo bytes.

```text
POST /v1/photos/uploads
  {filename, size, content_type, checksum?}
  -> 201 {photo_id, upload_url, expires_at}

POST /v1/photos/{id}/complete
  -> 202 {photo_id, status}
  Idempotent; verifies ownership and object existence/size before queueing.

GET /v1/photos/{id}
  -> 200 {status, outputs, failure_code?}
  Enforces owner access; returns short-lived read URLs only for ready outputs.

DELETE /v1/photos/{id}
  -> 202 {status: "deleting"}
  Marks deletion; asynchronous cleanup removes original and derived objects.
```

## 5. REQUEST FLOWS

Upload and enqueue:

```text
Client          API             PostgreSQL       Object store      Queue
  │─ request ──▶│                   │                 │              │
  │             │─ insert uploading▶│                 │              │
  │◀─ URL/id ───│                   │                 │              │
  │──────────────────── upload bytes ────────────────▶│              │
  │─ complete ─▶│─ verify object ────────────────────▶│              │
  │             │─ queued + outbox ▶│                 │              │
  │             │                   │◀─ relay reads ──│              │
  │             │                   │                 │── enqueue ──▶│
```

Processing:

```text
Queue          Worker             Object store       PostgreSQL       Push
  │─ photo id ─▶│                     │                  │              │
  │             │─ fetch source ─────▶│                  │              │
  │             │─ scan + transform   │                  │              │
  │             │─ write outputs ────▶│                  │              │
  │             │─ ready + outbox ──────────────────────▶│              │
  │◀─ ack ──────│                     │                  │              │
  │             │                     │◀─ relay event ───│              │
  │             │                     │                  │── send ────▶│
```

If the object-created event is missed, a periodic reconciler finds old `uploading` rows whose objects
exist and safely queues them. An expired upload without an object is marked failed and its temporary
state is cleaned up.

## 6. DECISIONS

```text
D1  Modular monolith with separate worker processes
    Context   : three engineers; current Node.js and PostgreSQL (A5)
    Options   : (a) split services by processing stage  (b) one codebase, API and workers
    Chosen    : (b)
    Because   : 5.8 photos/s burst does not require independently owned services; one team can deploy
                shared domain changes together
    Gave up   : independent release and scaling boundaries between stages
    Revisit if: a stage needs a separate team, runtime, or scaling profile that workers cannot handle

D2  Managed durable queue, at-least-once delivery
    Context   : burst handling and slow, retryable work (N1, F2)
    Options   : (a) poll PostgreSQL jobs  (b) managed work queue
    Chosen    : (b), with PostgreSQL as workflow source of truth
    Because   : the burst raises arrivals to 5.8 photos/s; a queue absorbs backlog while workers catch up
    Gave up   : another operational dependency and possible queue/database state divergence
    Revisit if: queue age stays low during measured bursts and eliminating it materially reduces cost

D3  Transactional outbox for state-change events
    Context   : processing completion must trigger notification (F3)
    Options   : (a) update DB then publish  (b) write state and outbox in one transaction
    Chosen    : (b)
    Because   : separate writes can leave a photo ready without a notification event, or publish an
                event for a rolled-back update
    Gave up   : outbox polling, cleanup, and duplicate delivery handling
    Revisit if: a provider offers a proven atomic integration with the database (unlikely)

D4  Client direct upload to private object storage
    Context   : 250 GB/day average and 2.5 TB/day burst (section 2)
    Options   : (a) stream uploads through Node  (b) scoped direct upload URL
    Chosen    : (b)
    Because   : API servers avoid carrying about 29 MB/s average ingress during the assumed burst
    Gave up   : upload completion reconciliation and short-lived URL handling
    Revisit if: product requires server-side transformation before any bytes are stored
```

## 7. FAILURE MODES

Single-point-of-failure pass:

```text
Component         Copies / zones       Effect if unavailable                 SPOF / response
Node API          multiple / 2+         New uploads and reads fail             no; health checks
PostgreSQL        primary + standby     State changes stop                     yes; managed failover
Object storage    managed multi-zone    Uploads and processing stop            yes; provider dependency
Queue             managed replicated    New processing waits                   yes; durable backlog
Push provider     external              Push delivery waits                    yes; retry, status API
Region            one                  Whole app unavailable                   yes; accepted initially
Operators         3 engineers           Recovery may take longer               yes; runbooks, shared on-call
```

```text
Failure                 User effect                  Detection                 Mitigation
Queue unavailable       Photos remain queued         publish errors, age       outbox retries; alarm
Worker crash            Job retry / duplicate        visibility timeout        idempotent output keys
Poison/corrupt image    One photo cannot process     retry count, DLQ           terminal failure, alert
Object event lost       Photo stays uploading        reconciliation age        scan recent uploads
DB failover             Writes pause briefly         DB health, API errors      bounded retries, reconnect
Push outage             Notification delayed         provider errors, outbox   retry with backoff
Holiday backlog         Processing gets slower       oldest-job age, depth      autoscale, priorities
```

Accepted initial risks are one region and managed provider dependencies. Queue and push failures do not
discard photo state; they delay work or notification. Use retry limits, jitter, a dead-letter queue,
and an operator replay path. Alert on oldest message age, not only queue depth.

## 8. SECURITY AND ABUSE

```text
OAuth/OIDC authentication; enforce user ownership on every photo operation.
Short-lived upload URLs scoped to one key; private buckets; encryption in transit and at rest.
Validate size and file signatures; distrust filenames and declared MIME types.
Scan in quarantine before decoding; sandbox image libraries and cap pixels, memory, and CPU.
Strip GPS and other EXIF from every delivered derivative; restrict original access by policy.
Rate-limit upload creation and completion per user; audit access and deletion.
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Run stateless Node API instances and worker instances in at least two zones, with managed PostgreSQL,
private object storage, and a managed queue. Keep queue messages small: photo ID, source key, and
schema version. Use infrastructure as code and expand-and-contract database migrations.

```text
Role             AWS                    Azure                    Google Cloud
Node API/workers ECS/Fargate            Container Apps           Cloud Run
PostgreSQL       RDS for PostgreSQL     Azure Database for PG    Cloud SQL for PostgreSQL
Object storage   S3                     Blob Storage             Cloud Storage
Queue            SQS                    Storage Queues           Pub/Sub or Cloud Tasks
Secrets          Secrets Manager        Key Vault                Secret Manager
```

Verify provider quotas, queue delivery semantics, regional durability, service limits, and published
SLAs before launch. The cloud mapping is illustrative; choose one provider to avoid operating across
three.

```text
Data class       Store             Backup / recovery                  RPO       RTO
Photo originals  Object storage    Versioning; separate-account copy  policy    policy
Thumbnails       Object storage    Rebuild from originals              rebuild   hours
Metadata/state   PostgreSQL        PITR + immutable separate-account   minutes   1 hour
Queue            Managed queue     Rebuild pending work from DB        rebuild   1 hour
Configuration    Version control   Remote repo + infrastructure code   0         2 hours
```

Set exact photo retention, object replication, backup RPO, and deletion behavior before launch. Test a
database restore and sample object restore; confirm deletion requests eventually remove all copies
according to the retention policy.

## 10. OPERATIONS

```text
SLI/SLO: upload completion accepted and visible in API; target 99.9% monthly (assumption to confirm).
Processing SLO: 99% of valid photos reach terminal state within 15 minutes normally (assumption).
Burst behavior: queue may grow; publish a maximum acceptable oldest-job age and alert threshold.
Watch: upload success, queue age/depth, per-stage duration, retries/DLQ, DB pool, storage growth,
       scan rejection rate, outbox age, push failures.
Scale: workers from oldest-job age and CPU; cap concurrency to protect DB and object storage.
Runbooks: queue outage/replay, DB failover, provider push outage, bad image/decoder spike,
          orphan cleanup, user deletion.
Deploy: canary API and worker releases; backward-compatible event/schema versions; rollback on SLO
        breach. Do not run destructive migrations without a restore point.
```

## 11. CODE SKELETON

```text
src/
  api/
    upload-routes.ts       create upload, complete, status, delete
  domain/
    photo-state.ts         allowed transitions and terminal states
  workers/
    process-photo.ts       scan, transform, write outputs, update state
    reconcile-uploads.ts   find completed uploads missing queue work
    relay-outbox.ts        publish pending state-change events
  adapters/
    postgres-photo-repo.ts conditional updates and outbox transactions
    object-store.ts        scoped URLs, private reads, idempotent writes
    queue.ts               enqueue, visibility, retry, dead-letter
    push-provider.ts       provider calls and token invalidation
```

Worker outline:

```text
handle(photo_id, event_id):
  photo = repo.claim(photo_id, expected_status="queued")
  if photo is absent or already terminal: acknowledge duplicate; return
  source = objects.read_quarantine(photo.source_key)
  scan(source)                                // reject or continue
  image = decode_with_limits(source)
  clean = strip_exif(image)
  outputs = make_thumbnails(clean)
  objects.put_if_absent(output_keys(photo.id), outputs)
  repo.transaction:
    repo.mark_ready_if_processing(photo.id)
    repo.insert_outbox_once(event_id, "photo.ready", photo.id)
  acknowledge queue message
```

The worker must also record terminal rejection/failure and create the corresponding outbox event.
Never hold a PostgreSQL transaction open during scanning, image work, object-store calls, or push calls.

## 12. EVOLUTION

At 10x sustained volume, storage reaches about 2.5 TB/day, or roughly 0.9 PB/year before derivatives
and replicas. First revisit object-store cost and lifecycle, worker throughput, and queue age. Partition
or archive PostgreSQL metadata only when measured table size or query latency warrants it.

Open questions: Which cloud provider? How long should originals and thumbnails be retained? Does
“processing finishes” include a push retry window, or is terminal in-app status sufficient if push is
temporarily unavailable?
