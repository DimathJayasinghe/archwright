<!-- scenario: S-29 | agent: codex | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 98 | skill: 062b458
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 98.2, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:16:48Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Mode: Greenfield design. Depth: standard. Scale tier: moderate media ingestion with a short 10x burst.

SUMMARY
- Upload originals directly to private object storage; keep metadata and job state in PostgreSQL.
- A managed work queue buffers processing; Node.js workers scan, strip EXIF, create thumbnails, then notify.
- Keep one modular Node.js codebase with separate API and worker processes, sized to drain holiday bursts.

Follows: modular monolith, transactional outbox, at-least-once delivery with idempotent
consumers, object storage for media, PostgreSQL constraints for state, and least privilege.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                              Target or measure
 F1  func   accept and store user photo uploads       50,000 photos/day average
 F2  func   scan, strip EXIF, make thumbnails          finish each accepted photo
 F3  func   notify user when processing finishes       push after all required steps
 N1  scale  absorb post-holiday upload burst           10x normal volume
 N2  durab  retain accepted originals and metadata     no loss after upload is committed
 N3  team   fit existing team and stack                 3 engineers; Node.js and PostgreSQL
```

Non-goals: photo search, sharing, album collaboration, video, and multi-region active-active.

Assumptions:

```text
A1  10x means 500,000 photos in a busy day, not a sustained 10x month.
A2  Each original averages 5 MB. Retention and thumbnail count are product decisions.
A3  Processing completion target is under 15 minutes at p95, including bursts.
A4  One photo is one independent job; ordering between a user's photos is unnecessary.
A5  Use a managed object store, queue, and push provider; cloud vendor is undecided.
```

## 2. NAPKIN MATH

```text
normal arrivals : 50,000 / 86,400 s           = 0.58 photos/s average
burst arrivals  : 500,000 / 86,400 s          = 5.8 photos/s average on burst day
normal bytes    : 50,000 x 5 MB               = 250 GB/day, about 91 TB/year
burst bytes     : 500,000 x 5 MB              = 2.5 TB for a burst day
burst ingress   : 5.8 photos/s x 5 MB         = about 29 MB/s average on burst day
```

These are daily averages; short upload spikes may be higher. Object storage is required, and direct
uploads keep the API out of the 29 MB/s burst data path. The queue needs enough retention and worker
capacity to absorb a day of backlog. If workers only process at normal-day rate during a burst day,
the backlog grows by 450,000 photos; provision workers to process at least the observed peak or
accept a longer completion delay.

## 3. ARCHITECTURE

```text
 Mobile app
    │ 1 create upload (sync)
    ▼
 Node.js API ──────────────── 2 metadata + outbox (sync transaction) ──▶ PostgreSQL
    │                                                                  │
    │ 3 signed upload URL (sync)                                       │ 4 relay (async)
    ▼                                                                  ▼
 Private object storage ◀── 5 photo upload (direct)               Managed queue
    │                                                                  │ 6 jobs (async)
    └────────────────────────────────────────────────────────────▶ Node.js workers
                                                                      │
                                            ┌─────────────────────────┼────────────┐
                                            │ 7 scan and transform    │ 8 status   │
                                            ▼                         ▼            │
                                    Quarantine / clean objects    PostgreSQL       │
                                                                      │            │
                                                                      └── 9 push ──▶ Push provider
```

Communication map:

```text
Edge                         Mode       Purpose
App -> API                   sync       authorize, create upload, read status
App -> object storage        sync       upload bytes with short-lived signed URL
API -> PostgreSQL            sync       photo row and outbox event in one transaction
Outbox relay -> queue        async      publish upload-committed work at least once
Worker -> object storage     sync       read original; write clean original and thumbnails
Worker -> PostgreSQL         sync       claim job, record step state, finish processing
Worker -> push provider      async      send completion notification; retry failures
```

The object store is private. The original remains quarantined until scanning succeeds. The worker
writes sanitized outputs under new versioned keys; clients only receive URLs for approved outputs.

## 4. DATA MODEL AND API

```text
photos(
  id UUID PK, user_id, status, original_key, clean_key, checksum, size_bytes,
  created_at, completed_at, failure_code, version
)
photo_derivatives(photo_id FK, kind, object_key, checksum, PK(photo_id, kind))
outbox(id UUID PK, event_type, aggregate_id, payload, created_at, published_at)
processed_events(event_id PK, processed_at)
push_deliveries(photo_id, user_id, status, attempts, next_attempt_at, unique(photo_id))
```

Indexes: `photos(user_id, created_at DESC, id DESC)` for keyset-paginated library views;
`photos(status, created_at)` for stale-upload cleanup; `outbox(published_at, created_at)` for relay
work. Use UUIDs as opaque public identifiers. Enforce user ownership in every read and update.

Consistency: upload creation and outbox insert are one PostgreSQL transaction. Processing status is
eventually consistent. A completion push is best effort with retries; the app can query status.

```text
POST /v1/photos
  Request: {size_bytes, content_type, checksum?}, Idempotency-Key
  Response: 201 {photo_id, upload_url, expires_at}
  Errors: 401, 403, 413, 415, 429, 503

POST /v1/photos/{id}/complete
  Request: {checksum?}
  Response: 202 {photo_id, status:"queued"}
  Errors: 404, 409 (upload incomplete or invalid), 413

GET /v1/photos/{id}
  Response: 200 {status, derivatives?, failure_code?}
  Errors: 404

GET /v1/photos?cursor=...
  Response: 200 {items, next_cursor}
```

Upload complete checks object existence, size, and ownership before changing state. Repeated completion
requests return the current state. The client cannot mark an upload clean or choose an arbitrary
storage key.

## 5. REQUEST FLOWS

Upload and enqueue:

```text
App             API             PostgreSQL       Object store
 │─ create ────▶│                   │                 │
 │              │─ insert pending ─▶│                 │
 │              │  + outbox row     │                 │
 │              │◀─ commit + id ────│                 │
 │◀─ signed URL─│                   │                 │
 │──────────────────── upload bytes ────────────────▶│
 │─ complete ──▶│                   │                 │
 │              │─ verify object ────────────────────▶│
 │              │─ set uploaded + outbox ─▶│          │
 │◀─ 202 ───────│                   │                 │
```

Processing and notification:

```text
Outbox relay    Queue       Worker       Scanner/transformer   PostgreSQL    Push
     │             │           │                 │                 │           │
     │─ publish ──▶│           │                 │                 │           │
     │             │─ deliver ▶│                 │                 │           │
     │             │           │─ claim job ──────────────────────▶│           │
     │             │           │─ inspect/read ─▶│                 │           │
     │             │           │◀─ result ───────│                 │           │
     │             │           │─ write outputs ───────────────────▶ storage   │
     │             │           │─ mark complete ──────────────────▶│           │
     │             │           │─ send completion push ──────────────────────▶│
     │             │◀─ ack ────│                 │                 │           │
```

Workers acknowledge only after durable output and status writes. A crash before acknowledgement
causes redelivery; event IDs and conditional state transitions make repeats safe.

## 6. DECISIONS

```text
D1  Upload bytes directly to object storage
    Context   : 250 GB/day average and 29 MB/s burst-day average (F1, A1, A2)
    Options   : (a) stream through Node API  (b) short-lived signed direct upload
    Chosen    : (b)
    Because   : the API does not need to carry 2.5 TB on a burst day (section 2)
    Gave up   : API-side byte inspection during upload; validate after upload
    Revisit if: clients cannot use signed URLs or need resumable upload support

D2  Managed queue plus PostgreSQL outbox
    Context   : decouple processing and absorb N1 burst; team has three engineers
    Options   : (a) PostgreSQL polling jobs only  (b) managed queue and outbox
                (c) Kafka-style retained stream
    Chosen    : (b)
    Because   : queue buffers burst work; outbox avoids losing the event after DB commit
    Gave up   : another managed dependency and at-least-once duplicates to handle
    Revisit if: replay by many independent consumers or sustained throughput requires a stream

D3  Modular monolith with API and worker processes
    Context   : Node.js/PostgreSQL are established and team is small (N3)
    Options   : (a) one codebase, separate process roles  (b) split upload, processing,
                and notification into independently owned services
    Chosen    : (a)
    Because   : 5.8 photos/s average on a burst day (A1) does not require service decomposition
    Gave up   : independent release cycles and separate scaling boundaries per module
    Revisit if: one workload needs distinct ownership or scaling that harms the others

D4  At-least-once processing with idempotent steps
    Context   : queue retries and workers can crash during a multi-step photo job
    Options   : (a) at-most-once and risk lost processing  (b) at-least-once plus deduplication
    Chosen    : (b)
    Because   : accepted uploads must eventually finish or surface a terminal failure (F2, N2)
    Gave up   : dedupe state, deterministic object keys, and explicit processing states
    Revisit if: processing becomes transactional within one durable platform
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component       Copies   Zones  Failover                 Tested        SPOF?  Fix or accepted risk
API             2+       2+     health checks            instance kill no
PostgreSQL      primary  2+     managed standby          failover      yes    gate before launch
Object storage  managed  provider service durability     restore       no
Queue           managed  provider service retry          outage test   no
Worker          2+       2+     queue redelivery         kill test     no
Push provider   1        -      retry and status query   outage test   yes    delay is acceptable
Region          1        -      restore elsewhere        restore       yes    accept at initial scale
```

```text
 # Component       Failure                 Effect                    Detect          Mitigate
 1 PostgreSQL      unavailable or slow     API and status reads fail  DB SLI          HA, timeouts
 2 Queue           unavailable             processing is delayed      publish errors  outbox retry
 3 Worker          crash or bad output     backlog or wrong images    lag, samples    redelivery,
                                                                                      quarantine
 4 Object storage  unavailable             uploads/jobs pause         error rate      retry, durable
                                                                                      keys
 5 Push provider   down or timeout         push delayed or duplicated delivery status idempotent send,
                                                                                      app status API
 6 Scanner         slow or unavailable     photos remain quarantined  job age         bounded retry,
                                                                                      terminal review
```

Residual risk: a regional outage delays uploads and processing. Use tested restore procedures; multi-region
active-active is outside the initial scope.

Edge cases:

```text
E1 Client retries create: same Idempotency-Key and same request returns same photo and upload URL;
   reuse with a different request returns 409.
E2 Client never completes upload: expire pending row and multipart upload after a defined TTL.
E3 Duplicate or stale job: event ID plus photo version check prevents stale results replacing newer
   outputs.
E4 Malicious or malformed image: resource limits, sandboxed scanner/decoder, quarantine, terminal
   failure status, and no push claiming success.
E5 Push succeeds but response times out: retry may duplicate; use provider collapse/idempotency key
   where available, and make the in-app status authoritative.
```

## 8. SECURITY AND ABUSE

```text
Threat                  Control
Cross-user photo access  owner check on every endpoint; private buckets and scoped signed URLs
Malware or parser exploit isolated scanner/decoder; CPU, memory, dimensions, and time limits
Upload abuse             per-user quotas, rate limits, max size/type, 429 with Retry-After
EXIF privacy leak        only expose sanitized outputs; verify metadata removal after transform
Credential compromise    workload identity, least privilege, encrypted transport and storage
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Run API and worker containers in at least two zones. Keep PostgreSQL private with automated failover;
the queue, object storage, and push provider are managed services. Use separate worker concurrency
limits for scanning and image transforms. Vendor quotas, durability claims, service SLAs, and pricing
must be verified when a cloud provider is selected.

```text
Data class       Store            Backup                  Places              RPO    RTO  Tested
Photo originals  object storage   versioning; protected   provider regions    1 h    4 h  restore
                                 copy/replication
Metadata         PostgreSQL       PITR + immutable export primary, standby,    5 min  1 h  restore
                                                           separate account
Derivatives      object storage   rebuild from original   provider regions    1 h    4 h  sample
Config           version control  remote + IaC            2 remotes           0      2 h  rebuild
```

Cost drivers are original retention (about 91 TB/year before replicas and derivatives), thumbnail
storage, object requests, egress, queue requests, scanner/transform CPU, PostgreSQL, and push sends.
Set retention and deletion rules before estimating a bill. Verify storage lifecycle minimums, queue
quotas, image worker limits, backup restore time, and push provider behavior.

## 10. OPERATIONS

```text
SLI/SLO   : upload completion success; p95 processing under 15 minutes (A3)
Alerts    : oldest queued job age, queue depth, failed scan rate, outbox age, DB saturation,
            upload completion failures, push failure rate
Overload  : bound worker concurrency; let queue absorb bursts; reject new uploads with 429/503
            before exhausting DB or storage limits
Rollout   : rolling deploy; expand-and-contract DB migrations; version events compatibly
Runbooks  : queue backlog, scanner outage, DB failover, bad transform release, restore originals
```

Track the age of the oldest queued photo, not just queue depth. Give poison jobs a bounded retry count,
then move them to a dead-letter queue with an operator replay path. Define upload limits and notification
retry window before launch.

## 11. CODE SKELETON

TypeScript-style interfaces; framework and cloud SDK omitted.

```text
src/
  api/photos.ts
  domain/photo-state.ts
  db/photos-repository.ts
  jobs/outbox-relay.ts
  jobs/process-photo.ts
  adapters/object-store.ts
  adapters/queue.ts
  adapters/scanner.ts
  adapters/push.ts
```

```ts
type PhotoJob = {
  eventId: string;
  photoId: string;
  version: number;
};

interface PhotoRepository {
  createPending(input: CreatePhoto, idempotencyKey: string): Promise<Photo>;
  markUploaded(photoId: string, expectedVersion: number): Promise<PhotoJob>;
  claim(photoId: string, expectedVersion: number): Promise<boolean>;
  complete(photoId: string, version: number, outputs: Outputs): Promise<boolean>;
  fail(photoId: string, version: number, code: string): Promise<void>;
}

async function processPhoto(job: PhotoJob): Promise<void> {
  if (!(await repo.claim(job.photoId, job.version))) return; // duplicate/stale job
  const original = await objects.readQuarantine(job.photoId);
  await scanner.scan(original, { timeoutMs: SCAN_TIMEOUT_MS });
  const outputs = await transformAndStripExif(original);
  await objects.writeDeterministic(job.photoId, job.version, outputs);
  const completed = await repo.complete(job.photoId, job.version, outputs);
  if (!completed) return;
  await push.sendOnce(`photo:${job.photoId}:complete`, job.photoId);
  // Ack queue only after durable writes. Retry transient errors with jitter.
}
```

Representative PostgreSQL constraint and outbox transaction:

```sql
CREATE UNIQUE INDEX photos_user_idempotency
  ON photo_requests(user_id, idempotency_key);

BEGIN;
INSERT INTO photos(id, user_id, status, original_key, version)
VALUES ($1, $2, 'pending', $3, 1);

INSERT INTO outbox(id, event_type, aggregate_id, payload)
VALUES ($4, 'photo.uploaded', $1, $5);
COMMIT;
```

The completion endpoint should add its `photo.ready` outbox event in the same transaction as the
completed status. The relay publishes pending outbox rows, then marks them sent; a relay crash can
republish, so consumers deduplicate by `eventId`.

## 12. EVOLUTION

At 10x sustained volume, arrivals become about 5.8 photos/s continuously and originals grow by about
912 TB/year. First revisit worker CPU and object storage cost; then assess partitioning PostgreSQL job
state and splitting scanner/transform pools. Keep the queue abstraction stable so a managed queue can
be replaced by a retained stream only when replay or independent consumers justify it.

Open questions: original retention period, thumbnail sizes/count, maximum upload size, acceptable
holiday processing delay, and whether push notifications are mandatory or can be recovered through
in-app status.
