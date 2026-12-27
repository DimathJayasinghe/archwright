<!-- scenario: S-29 | agent: codex | variant: skill | run: 61
     date: 2026-12-26 | exit: 0 | seconds: 93 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 61, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 92.9, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:48:19Z", "variant": "skill"} -->

# Photo backup: event driven backend

Mode: greenfield design. Depth: standard. Scale tier: small average with bursty ingestion.
Platform: provider neutral; cloud examples in section 9.

SUMMARY
- Keep the product API as a Node.js modular monolith with PostgreSQL for metadata and an object
  store for photo bytes.
- Uploads land in quarantine; durable events drive scanning, EXIF stripping, thumbnail creation,
  and a completion notification.
- Use at-least-once delivery with idempotent workers, a transactional outbox, and visible processing
  states so retries and partial failures are recoverable.

Follows: transactional outbox, work queue, at-least-once delivery with idempotent consumers,
hexagonal ports and adapters, least privilege, and expand-and-contract migrations.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                      Target or measure
 F1  func   accept a photo and track its processing state     pending -> ready/failed
 F2  func   scan, strip EXIF, create thumbnails per photo     all steps recorded
 F3  func   notify the owner when processing finishes         best effort with retry
 N1  scale  handle holiday burst                              10x normal upload rate
 N2  durab  don't lose acknowledged uploads                   durable object + DB record
 N3  secur  private user photos                               authorized access only
 N4  ops    small team can operate it                         3 engineers; managed queue/storage

Non-goals: album sharing, editing, face recognition, and synchronous image processing.

Assumptions:
- A1: photos are retained indefinitely; originals after EXIF stripping are not retained.
- A2: each photo produces 3 thumbnails averaging 250 KB in total.
- A3: one upload is one photo; resumable uploads are supported by the object store.
- A4: worker capacity is tuned by load tests; each task has bounded CPU, memory, and runtime.
- A5: notification means send a push request to a provider; delivery to a device is not guaranteed.
```

## 2. NAPKIN MATH

```text
 normal photos  : 50,000 / 86,400 s                   = 0.58 photos/s
 burst photos   : 500,000 / 86,400 s                  = 5.79 photos/s
 normal bytes   : 50,000 x 5 MB                       = 250 GB/day
 burst bytes    : 500,000 x 5 MB                      = 2,500 GB/day
 annual original: 250 GB/day x 365                    = 91,250 GB/year (~91 TB)
 annual thumbs  : 50,000 x 0.25 MB x 365              = 4,562.5 GB/year (~4.6 TB)
 burst bandwidth: 5.79 photos/s x 5 MB                = 28.95 MB/s (~232 Mbit/s)
 queue work     : 500,000 photos/day in burst         = 5.79 photo workflows/s average
```

The queue absorbs the burst and makes processing delay visible; it does not remove the need for
workers to catch up. At this rate, PostgreSQL can hold metadata and job state. The large and growing
payload belongs in object storage. Actual retention, derivatives, replication, and upload concurrency
determine the storage bill; confirm those before launch.

## 3. ARCHITECTURE

```text
 Client
   │ 1 create upload (sync)
   ▼
 Node.js API ─────── sync ──────▶ PostgreSQL
   │ 2 signed upload URL (sync)    photo + outbox
   ▼
 Private object storage (quarantine)
   │ 3 upload bytes (direct)
   │ 4 upload-complete event (async)
   ▼
 Queue ◀──── 5 outbox relay (async) ◀──── PostgreSQL
   │ 6 process task (async)
   ▼
 Node.js processing workers
   │ 7 scan -> strip EXIF -> thumbnails (async)
   ├──────────────▶ Private object storage (clean outputs)
   ├──────────────▶ PostgreSQL (state + outbox)
   │ 8 photo.ready event (async)
   ▼
 Notification worker ── 9 push (async) ──▶ Push provider ──▶ Device
```

Communication map: 1, 2, and metadata writes are synchronous. 3 bypasses the API for large
payloads. 4 and 5 are duplicate-tolerant event paths. 6 and 7 are bounded background work.
8 is committed with the `ready` state via an outbox. 9 is retried independently. Queue messages
carry IDs and object keys, not photo bytes.

## 4. DATA MODEL AND API

```text
 photos(
   id UUID PK, owner_id, status, source_key, clean_key, checksum,
   created_at, updated_at, failure_code, version
 )
 thumbnails(photo_id FK, size, object_key, checksum, PK(photo_id, size))
 outbox(id UUID PK, aggregate_id, event_type, payload JSONB, created_at, sent_at)
 idempotency(owner_id, key, request_hash, photo_id, PK(owner_id, key))
```

Access patterns: `photos(owner_id, created_at DESC, id)` for a user's library; `photos(status,
updated_at)` for reconciliation; thumbnails by `(photo_id, size)`. Apply owner authorization
in every API query. Store UTC timestamps. Signed object URLs are short lived and private.

```text
 POST /v1/photos
   {filename, content_type, size, checksum?, idempotency_key}
   -> 201 {photo_id, upload_url, expires_at}
   Reject over-limit size or unsupported media with 413/415.

 POST /v1/photos/{id}/complete
   -> 202 {status:"uploaded"}
   Verify owner, object existence, size and checksum; idempotent.

 GET /v1/photos/{id}
   -> 200 {status, thumbnails?, failure_code?}
   -> 404 for missing or not owned; use same response to prevent enumeration.

 GET /v1/photos/{id}/content?size=...
   -> 302 short-lived signed URL after owner check.
```

State transitions are conditional updates using `version` or the expected prior status. A duplicate
completion request or event returns the existing result. `ready` means all required derivatives
exist and metadata is committed; it does not mean the push provider delivered the notification.

## 5. REQUEST FLOWS

Upload and enqueue:

```text
Client          API             PostgreSQL          Object storage
  │ POST photo    │                  │                    │
  │──────────────▶│ insert pending + │                    │
  │               │ outbox in tx     │                    │
  │               │─────────────────▶│                    │
  │◀──────────────│ signed URL       │                    │
  │ PUT bytes directly───────────────────────────────────▶│
  │ POST complete │                  │                    │
  │──────────────▶│ HEAD/verify object───────────────────▶│
  │               │ mark uploaded +  │                    │
  │               │ outbox in tx     │                    │
  │               │─────────────────▶│                    │
  │◀──────────────│ 202              │                    │
```

Processing and notification:

```text
Outbox relay    Queue       Worker       Object store      PostgreSQL    Push provider
     │ publish     │            │              │                │               │
     │────────────▶│ deliver    │              │                │               │
     │             │───────────▶│ claim task   │                │               │
     │             │            │ download     │                │               │
     │             │            │─────────────▶│                │               │
     │             │            │ scan, strip EXIF, resize      │               │
     │             │            │ upload clean files───────────▶│               │
     │             │            │ update ready + outbox────────▶│               │
     │             │            │ ack task     │                │               │
     │             │            │              │ event via relay│               │
     │             │            │              │                │── notify ────▶│
```

## 6. DECISIONS

```text
D1  Store image bytes in private object storage
    Context   : 250 GB/day normal input and about 91 TB/year (N2, section 2)
    Options   : (a) PostgreSQL large objects  (b) private object storage
    Chosen    : (b)
    Because   : photo payload dominates metadata by orders of magnitude (section 2)
    Gave up   : a single transactional store for metadata and files
    Revisit if: retention or derivative volume changes the storage tier economics

D2  Use a managed work queue and Node.js workers
    Context   : burst reaches 5.79 workflows/s on daily average (N1, section 2)
    Options   : (a) PostgreSQL job polling  (b) managed queue
    Chosen    : (b)
    Because   : buffering and worker concurrency are needed for holiday bursts (N1)
    Gave up   : another managed dependency and eventual processing delay
    Revisit if: queue cost or operations exceed a Postgres-backed job table at measured load

D3  Use a transactional outbox for state changes that enqueue work
    Context   : DB state and event publication must survive crashes (F1, N2)
    Options   : (a) DB write then publish  (b) outbox row in same transaction
    Chosen    : (b)
    Because   : separate writes can commit only one side of the operation (F1)
    Gave up   : relay polling, outbox cleanup, and duplicate deliveries
    Revisit if: durable CDC is already operated and verified by the team

D4  Keep the core as a modular monolith with separate worker processes
    Context   : one team of three; processing is asynchronous (N4)
    Options   : (a) microservices per processing stage  (b) API plus worker modules
    Chosen    : (b)
    Because   : stages do not need independent ownership or deploy cadence (N4)
    Gave up   : independent runtime and scaling choices for each stage
    Revisit if: one stage needs a different runtime or sustained independent scaling
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies  Zones   Failover             Tested        SPOF?  Fix or accepted risk
DNS / edge          managed global  provider             n/a           no
API                 2+      2+      health checks        kill instance no
PostgreSQL          primary+standby 2 promotion          failover drill no
Object storage      managed multi-zone provider           restore drill no
Queue               managed multi-zone provider           outage test  no
Workers             2+      2+      queue redelivery     kill worker   no
Push provider       1       -       retry and queue      outage test   yes    delay accepted (A5)
Region              1       -       restore elsewhere    restore drill yes   region outage
Three engineers     3       -       runbooks + rotation  tabletop      yes   accepted small-team risk
```

```text
#  Component      Failure             Effect                 Detect            Mitigate
1  Object store   slow/unavailable    uploads or outputs stall storage errors   retry, queue, alert
2  Queue          unavailable         backlog grows            oldest age       durable outbox, retry
3  Worker         crash/poison image  task repeats or parks    DLQ, fail count  idempotency, cap
4  PostgreSQL     unavailable         API/state updates stop   DB health        HA, bounded pool
5  Push provider  slow/down           notification delayed     send error/age   retry, dedupe key
6  Bad deployment wrong image output  bad derivatives          checksum/sample  canary, rollback
```

Residual risk: a region outage delays upload processing until failover or restore. Set an explicit
regional recovery target before launch.

```text
#   Edge case                              Handling
E1  Client retries after upload timeout    idempotency key + object checksum; reuse photo row
E2  Completion event arrives twice/early   verify object; conditional state transition
E3  Worker dies after writing outputs      deterministic keys + upsert; redelivery resumes safely
E4  Notification send times out            dedupe key; reconcile provider result where supported
E5  Poison or decompression-bomb image      sandbox limits; bounded memory/time; dead-letter
E6  User deletes while worker is running   tombstone/version check before publish; purge outputs
```

## 8. SECURITY AND ABUSE

```text
Threat                         Control
Cross-user photo access        owner check on every endpoint; private buckets
Fake image or oversized input  content sniff, size/pixel limits, isolated scanner
Malware in uploaded file       quarantine; scan before clean output is readable
EXIF location leakage          strip metadata before writing clean outputs
Abusive upload volume          per-account quotas, rate limits, storage lifecycle policy
Worker compromise              isolated role; read quarantine, write clean prefix only
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Run a small container platform or managed app runtime across two or more zones. Deploy the API
and workers from one Node.js codebase as separate processes. Keep PostgreSQL private, pool
connections, and use workload identity. Do not run Kubernetes for this team and throughput absent
a platform requirement.

```text
Role            AWS                         Azure                  Google Cloud
API / workers   ECS or App Runner           Container Apps         Cloud Run
PostgreSQL      RDS PostgreSQL              Azure Database         Cloud SQL
Object storage  S3                          Blob Storage           Cloud Storage
Queue           SQS                         Service Bus Queue      Pub/Sub
Push            provider integration        provider integration   provider integration
```

Cost is driven mainly by retained original bytes, thumbnail copies, replication, upload/download
egress, object operations, worker CPU for image decode and scanning, and queue requests. Verify
provider service features, regional availability, quotas, and prices against current docs.

```text
Data class        Store             Backup                    Places           RPO     RTO   Tested
Metadata/outbox   PostgreSQL        PITR + immutable export   2 zones + vault  5 min   1 h   restore drill
Photo objects     object storage    versioning + replication  2 regions        1 h     4 h   sample restore
Queue             managed queue     rebuild from outbox       managed          rebuild 1 h   replay drill
Config            version control   remote + IaC              2 remotes        0       2 h   rebuild
```

## 10. OPERATIONS

```text
SLIs   : upload completion success; queue oldest-message age; processing success and duration;
         push acceptance rate; PostgreSQL pool saturation; object storage errors
SLOs   : A6 target: 99.9% of valid uploads accepted monthly; 99% processed within 15 minutes
         during normal load; burst target set after worker load test
Alerts : queue age > 5 min; DLQ nonzero; no worker heartbeat; DB disk/pool pressure; failed scan
Roll   : canary worker version; keep event schema backward compatible; expand/contract DB changes
Runbooks: queue replay, poison photo review, object restore, DB failover, push-provider outage
```

## 11. CODE SKELETON

TypeScript / Node.js; framework-neutral. The client completion call is the reliable trigger;
a storage event can be a secondary reconciliation signal.

```ts
type PhotoStatus = "pending" | "uploaded" | "processing" | "ready" | "failed";

type PhotoUploaded = {
  eventId: string;
  photoId: string;
  ownerId: string;
  sourceKey: string;
  schemaVersion: 1;
};

interface PhotoRepo {
  markUploadedAndOutbox(photoId: string, ownerId: string): Promise<void>; // D3
  claim(photoId: string): Promise<boolean>;                              // D4
  markReadyAndOutbox(photoId: string, outputs: Output[]): Promise<void>; // D3
}

interface Queue {
  publish(message: PhotoUploaded): Promise<void>;
  ack(message: PhotoUploaded): Promise<void>;
  retryOrDeadLetter(message: PhotoUploaded, reason: string): Promise<void>;
}

async function processPhoto(msg: PhotoUploaded, deps: Deps): Promise<void> {
  if (!await deps.photos.claim(msg.photoId)) return; // duplicate or already terminal
  try {
    const input = await deps.objects.get(msg.sourceKey, { timeoutMs: 30_000 });
    const clean = await deps.scanner.scanAndStripExif(input, {
      maxPixels: 80_000_000, maxRuntimeMs: 120_000,
    });
    const thumbs = await deps.images.makeThumbnails(clean);
    const outputs = await deps.objects.putDeterministic(msg.photoId, clean, thumbs);
    await deps.photos.markReadyAndOutbox(msg.photoId, outputs);
    await deps.queue.ack(msg);
  } catch (err) {
    await deps.queue.retryOrDeadLetter(msg, classify(err)); // bounded retry + DLQ
    throw err;
  }
}
```

The `claim` and final update use a transaction with conditional status/version changes.
Production code must ensure acknowledgement happens only after the database commit. If the worker
crashes after commit but before acknowledgement, redelivery sees `ready` and exits. The outbox relay
publishes with retry and marks rows sent only after broker acceptance.

## 12. EVOLUTION

At 10x burst, daily-average workflow rate is 5.79 photos/s; partition workers by photo ID and
scale on oldest-message age. The first likely bottleneck is image decode/scanning CPU, so benchmark
large and malformed images and cap concurrent jobs per worker. If backlog grows beyond the 15-minute
target, increase worker concurrency or temporarily accept a longer processing SLO.

Open questions, with defaults used above:

1. Retention: default indefinite, which reaches about 91 TB/year of originals before copies.
2. Push provider and delivery expectation: default provider acceptance only, not device delivery.
3. Hosting platform and region: default one region with multi-zone managed services.
