<!-- scenario: S-29 | agent: codex | variant: skill | run: 73
     date: 2026-12-26 | exit: 0 | seconds: 137 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 73, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 137.2, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T18:02:17Z", "variant": "skill"} -->

Greenfield design. Depth: standard. Scale tier: 50,000 photos/day, with a 10x holiday burst.
Platform: neutral design; AWS, Azure, and Google Cloud mappings below.

- Keep the photo bytes in private object storage and use PostgreSQL for metadata and workflow state.
- Upload directly to storage; a durable queue buffers scan and image-processing work.
- Run one Node.js modular backend with separate API and worker processes; avoid a microservice fleet for three engineers.

Follows: modular monolith with event-driven workers, transactional outbox, idempotent consumers,
valet-key uploads, and expand-and-contract migrations.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type    Requirement                            Target or measure
 F1  func    accept private photo uploads           originals retained; per-user ownership
 F2  func    scan, strip EXIF, create thumbnails     publish completion only after all succeed
 F3  func    notify user when processing finishes   retry transient push-provider failures
 N1  avail   upload and processing API               99.9% monthly (assumed)
 N2  durab   accepted photo and job state            RPO 5 min (assumed)
 N3  scale   absorb holiday upload burst              queue absorbs 10x daily volume
 N4  team    use existing Node.js and PostgreSQL      three engineers; managed queue/storage assumed
```

Non-goals: photo search, albums, sharing, cross-region active-active, and real-time progress
streaming.

Assumptions:

- A1: 50,000 photos/day at 5 MB each; holiday burst is 10x and can last a full day.
- A2: originals are retained for five years; thumbnail sizes and retention are not specified.
- A3: processing is acceptable within 15 minutes at p95 during normal load and 60 minutes
  during the holiday burst.
- A4: one photo creates three thumbnails averaging 0.5 MB total; this is an estimate to validate.
- A5: uploads are authenticated, and a photo has one owning user.
- A6: one region with multiple availability zones is acceptable; region-loss recovery is slower.

## 2. NAPKIN MATH

```text
Normal arrivals : 50,000 / 86,400 s = 0.58 photos/s
Holiday arrivals: 500,000 / 86,400 s = 5.8 photos/s
                 -> queue consumers can scale to the holiday rate; upload request rate is small

Daily originals: 50,000 x 5 MB = 250 GB/day
Holiday bytes  : 500,000 x 5 MB = 2.5 TB/day
Upload network : 250 GB x 8 / 86,400 s = 23 Mbit/s average
Holiday network: 23 Mbit/s x 10 = 230 Mbit/s average during burst
                 -> client-to-object-store upload avoids routing these bytes through Node.js

Annual originals: 50,000 x 5 MB x 365 = 91.25 TB/year
Five-year total : 91.25 TB/year x 5 = 456 TB raw originals
Estimated thumbs: 50,000 x 0.5 MB x 365 = 9.1 TB/year
                 -> object storage lifecycle, retention, and egress dominate cost

Work stages/day : 50,000 x 3 = 150,000 stage attempts/day
Holiday stages  : 500,000 x 3 = 1.5M stage attempts/day
Holiday rate    : 1.5M / 86,400 s = 17.4 stage attempts/s
                 -> modest compute throughput; image size, decode safety, and backlog age matter
```

The stage estimate counts scan, EXIF stripping, and thumbnail generation. Retries add load.
Budget extra capacity for retries and temporary files. The assumed 0.5 MB thumbnail total (A4)
must be replaced with measured output sizes.

## 3. ARCHITECTURE

```text
Mobile app
   │ 1 create upload intent (sync HTTPS), then upload bytes (direct HTTPS)
   ▼
┌───────────────────────────────┐       2 metadata + outbox (sync)
│ Node API (stateless)          │─────────────────────────────┐
└───────────────┬───────────────┘                             ▼
                │ 1 signed upload URL              ┌────────────────────┐
                ▼                                  │ PostgreSQL         │
┌───────────────────────────────┐                  │ photo + outbox     │
│ Private object storage        │                  └─────────┬──────────┘
│ originals / derivatives       │                            │ 3 publish (async)
└───────────────┬───────────────┘                            ▼
                │ 4 upload complete event             ┌───────────────┐
                └────────────────────────────────────▶│ Durable queue │
                                                      └──────┬────────┘
                                                             │ 5 jobs (async)
                                                ┌────────────▼────────────┐
                                                │ Node workers            │
                                                │ scan → strip → thumbs   │
                                                └──────┬──────────┬──────┘
                                                       │ 6 state + event
                                                       ▼
                                                  PostgreSQL
                                                       │ 7 notify (async)
                                                       ▼
                                                ┌───────────────┐
                                                │ Push provider │
                                                └───────────────┘
```

Communication map:

```text
1  API → PostgreSQL and object storage: sync upload intent; signed URL returned to client
2  API → PostgreSQL: sync transaction creates photo row and outbox record
3  Outbox dispatcher → queue: async, at-least-once publish
4  Object storage → API callback or client completion endpoint: sync validation of object
5  Queue → workers: async delivery, duplicate and reordered messages allowed
6  Workers → storage and PostgreSQL: async processing and conditional state transitions
7  Completion outbox → notification queue → push provider: async and retryable
```

## 4. DATA MODEL AND API

Access patterns: list a user’s photos by creation time; fetch one photo by ID and owner;
claim/retry processing stages; find undelivered outbox records. Do not store photo bytes in
PostgreSQL.

```text
photos(
  id uuid primary key,
  user_id uuid not null,
  status text not null,
  original_key text not null unique,
  original_bytes bigint,
  checksum text,
  created_at timestamptz not null,
  completed_at timestamptz,
  failure_code text
)
index photos(user_id, created_at desc, id)

photo_assets(
  photo_id uuid not null references photos(id),
  kind text not null,
  object_key text not null unique,
  bytes bigint,
  primary key(photo_id, kind)
)

processing_steps(
  photo_id uuid not null references photos(id),
  step text not null,
  status text not null,
  attempts int not null default 0,
  updated_at timestamptz not null,
  primary key(photo_id, step)
)

outbox(
  id uuid primary key,
  aggregate_id uuid not null,
  event_type text not null,
  payload jsonb not null,
  created_at timestamptz not null,
  published_at timestamptz
)
```

Endpoints:

```text
POST /v1/photo-uploads
  Input: { filename?, content_type, bytes, checksum? }, Idempotency-Key
  Output: 201 { photo_id, upload_url, expires_at }
  Behavior: create pending row; issue short-lived, single-object upload URL.

POST /v1/photos/{photo_id}/complete
  Output: 202 { photo_id, status: "uploaded" }
  Behavior: verify object exists, size/type/checksum, then transactionally mark uploaded
            and insert PhotoUploaded into outbox. Repeat is safe.

GET /v1/photos/{photo_id}
  Output: 200 { status, assets[] } or 404
  Behavior: owner-scoped status read.

GET /v1/photos?cursor=...
  Output: 200 { items[], next_cursor? }
  Behavior: keyset pagination by (created_at, id); owner filter required.
```

State machine:

```text
pending_upload → uploaded → scanning → sanitizing → thumbnailing → complete
      │              │           │            │             │
      └──────────────┴───────────┴────────────┴─────────────┴→ failed
```

A retry returns a step to its active state. `complete` is written only after all required
asset rows exist. A `failed` photo can be retried by an explicit retry operation or a
dead-letter replay after repair.

## 5. REQUEST FLOWS

Upload:

```text
Client             API              PostgreSQL       Object storage
  │ POST intent     │                    │                  │
  │────────────────▶│ insert pending     │                  │
  │                 │───────────────────▶│                  │
  │                 │ signed URL         │                  │
  │◀────────────────│                    │                  │
  │ PUT photo bytes (direct, sync)                          │
  │────────────────────────────────────────────────────────▶│
  │ POST complete  │                    │                  │
  │────────────────▶│ HEAD/check object ──────────────────▶│
  │                 │ BEGIN; mark uploaded + insert outbox │
  │                 │───────────────────▶│                  │
  │ 202 uploaded    │                    │                  │
  │◀────────────────│                    │                  │
```

Processing and notification:

```text
Outbox dispatcher     Queue         Worker          Storage       PostgreSQL      Push
       │ publish event  │              │                │               │           │
       │───────────────▶│              │                │               │           │
       │                │ deliver      │                │               │           │
       │                │─────────────▶│                │               │           │
       │                │              │ scan original  │               │           │
       │                │              │───────────────▶│               │           │
       │                │              │ sanitized copy │               │           │
       │                │              │───────────────▶│               │           │
       │                │              │ thumbnails     │               │           │
       │                │              │───────────────▶│               │           │
       │                │              │ mark complete + completion outbox          │
       │                │              │───────────────────────────────▶│           │
       │                │              │ ack job         │               │           │
       │                │◀─────────────│                │               │           │
       │                │ notify event ────────────────▶ notification worker ─────▶│
```

Each event carries `event_id`, `photo_id`, `user_id`, and schema version. Consumers use
`event_id` plus the unique `(photo_id, step)` state to make duplicate deliveries harmless.
Acknowledge only after durable state and output objects are recorded.

## 6. DECISIONS

```text
D1  Direct-to-object-store uploads
    Context   : 250 GB/day normally and 2.5 TB/day on holiday (A1)
    Options   : (a) stream uploads through Node API  (b) signed direct upload
    Chosen    : (b)
    Because   : 230 Mbit/s holiday average would otherwise traverse the API fleet (A1)
    Gave up   : simple single-request upload handling; clients need completion and retry logic
    Revisit if: uploads are consistently below 100 MB/day -> proxying may be simpler

D2  Node modular monolith plus async workers
    Context   : three engineers, existing Node.js and PostgreSQL (N4)
    Options   : (a) separate microservices per processing step  (b) one codebase,
                separate API and worker processes
    Chosen    : (b)
    Because   : 17.4 holiday stage attempts/s is modest and does not require independent services
    Gave up   : independent deploys and language/runtime choice for each processor
    Revisit if: a step needs distinct hardware or its own team/on-call ownership

D3  PostgreSQL outbox plus managed durable queue
    Context   : upload state and work publication must agree; burst volume is 10x (N3)
    Options   : (a) publish directly after DB commit  (b) outbox dispatcher to queue
                (c) run PostgreSQL as the job queue
    Chosen    : (b)
    Because   : a crash between DB commit and publish loses work in (a); the outbox makes
                publication retryable without a distributed transaction
    Gave up   : dispatcher code and duplicate queue deliveries; consumers must be idempotent
    Revisit if: outbox lag is consistently below one second and queue operations are burdensome

D4  One durable queue with separate job types and notification subscription
    Context   : processing is slow and push can fail independently (F2, F3)
    Options   : (a) process inside upload request  (b) queue workers and notification worker
    Chosen    : (b)
    Because   : 500,000 uploads/day can create 1.5M processing stages/day during a burst
    Gave up   : completion is eventual; queue lag is visible to users as processing status
    Revisit if: notification delivery must be ordered or audited beyond provider acceptance
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies       Zones   Failover                 Tested      SPOF? Fix / accepted risk
DNS + edge         managed      global  provider                 verify      no
Load balancer      managed      2+      provider                 verify      no
Node API           2+           2+      health checks            gate        no
PostgreSQL         primary+HA   2+      standby promotion        gate        no
Object storage     managed      provider provider durability      verify      no
Queue              managed      provider provider durability      verify      no
Push provider      1            -       retry and later replay    outage test yes   F3 delayed
Region             1            -       restore elsewhere         restore     yes   A6 accepted
```

```text
 # Component       Failure             Effect                 Detect            Mitigate
 1 API             instance down       intent/completion fail  5xx and health    multi-zone replicas
 2 PostgreSQL      failover or slow    API and state lag       latency, conns    HA, pool, bounded retry
 3 Object storage  timeout or 5xx      upload/process delayed  error rate        client retry, worker retry
 4 Queue           unavailable         jobs remain in outbox   outbox age        retry dispatch, alert
 5 Worker          crash or poison     backlog or repeat work  queue age, DLQ    idempotency, bounded retries
 6 Scanner         unavailable/timeout photo stays unapproved  step age          retry; fail closed
 7 Push provider   down or rejects     notification delayed    delivery errors   retry transient; dead-letter
 8 Bad image       huge/corrupt input  worker resource spike   decode limits     isolate, reject, DLQ
```

Residual risk: a region outage pauses service and processing. A6 accepts restore-based
recovery; the multi-zone design does not provide region survival.

Edge cases:

```text
 ID  Case                         Handling
 E1  Client retries upload intent  Idempotency-Key returns the same photo and upload intent.
 E2  Completion arrives twice      Conditional state update and unique outbox event prevent
                                   duplicate logical processing.
 E3  Object exists but row pending Reconcile stale pending rows; verify object before enqueue.
 E4  Worker crashes after output   Deterministic asset key and upserted step state allow retry.
 E5  Photo deleted during work     Check row state before publishing assets; cleanup orphan files.
 E6  Malformed or decompression-   Enforce byte, dimension, pixel, and CPU limits; fail closed.
     bomb image
```

## 8. SECURITY AND ABUSE

```text
Threat                         Control
Cross-user photo access        Authenticate; check owner on every status/list/download request
Leaked upload URL              Short expiry, one object key, size/type constraints where supported
Malware or parser exploit      Isolated scanner/decoder workers; patch dependencies; fail closed
EXIF location disclosure       Strip metadata from sanitized output; never serve original by default
Storage disclosure             Private bucket/container, encryption, short-lived signed downloads
Upload abuse                    Per-account quotas, rate limits, byte limits, 429 with Retry-After
```

Keep originals private and make sanitized derivatives the normal download path. Define deletion
and retention policy before launch; originals contain personal data.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run API and workers as managed containers in two or more zones, in one region. Keep PostgreSQL
private with fixed connection pools; workers use separate credentials and bounded concurrency.
The client uploads directly to object storage. Exact service quotas, regional availability, and
prices must be verified against provider documentation.

```text
Role                 AWS                         Azure                    Google Cloud
Node API / workers   ECS Fargate                 Container Apps           Cloud Run
PostgreSQL           RDS for PostgreSQL           Azure Database for PG    Cloud SQL for PostgreSQL
Object storage       S3                           Blob Storage             Cloud Storage
Durable queue        SQS                          Service Bus Queue        Cloud Tasks or Pub/Sub
Secrets              Secrets Manager + KMS        Key Vault                Secret Manager + KMS
```

Use a queue when each job should be retried and acknowledged independently. If separate
notification and processing subscriptions need the same event, choose a pub/sub product or
fan out through an outbox dispatcher. Verify ordering, retention, visibility timeout, payload
size, and dead-letter behavior for the selected queue.

```text
Data class        Store            Backup                         Places            RPO     RTO   Tested
Metadata/outbox   PostgreSQL       PITR + immutable daily export  2 zones + vault  5 min   1 h   restore gate
Photo originals   Object storage   versioning + cross-account     2 zones + vault  1 h     4 h   sample gate
Derivatives       Object storage   regenerate from original       same as source   1 day   4 h   rebuild gate
Config            Git + IaC        second remote                  2 remotes         0       2 h   rebuild
Secrets           secret manager   provider replication/backup    2 zones           0       1 h   restore gate
Queue             managed queue    rebuild from DB outbox         provider          0       1 h   replay gate
```

Object storage versioning and backup retention need a deletion policy: versioning can retain
deleted personal data. The immutable vault should have a defined expiry and access process.

Cost drivers: retained original bytes, derivative bytes, object requests, cross-region backup,
download egress, PostgreSQL storage/backups, queue requests, and image-processing CPU. Use each
provider’s pricing calculator; verify prices and quotas before launch.

## 10. OPERATIONS

```text
SLIs / SLOs  : upload intent and completion success 99.9% monthly (N1);
               processing completion within 15 min p95 normal, 60 min holiday (A3)
Alerts       : oldest queue age, outbox age, DLQ count, worker errors, storage failures,
               PostgreSQL connections/lag/disk, push failures
Capacity     : scale workers on oldest-message age and queue depth; cap concurrency per user
Rollout      : canary API and workers; expand-and-contract DB migration; version event schemas
Runbooks     : queue outage/replay, scanner outage, poison image, object orphan cleanup,
               DB restore, push-provider outage
```

Treat a push provider’s accepted response as “submitted,” not proof the device displayed it.
Use a stable notification key such as `photo_id + "processing-complete"` to reduce duplicates.
Keep photo status queryable so a missed push does not hide completion.

## 11. CODE SKELETON

TypeScript with framework-neutral ports; exact framework can follow the existing Node app.

```text
src/
  modules/photos/{api,service,repository}.ts
  modules/processing/{consumer,steps}.ts
  modules/notifications/{consumer,push}.ts
  adapters/{postgres,object-storage,queue}.ts
  outbox/{dispatcher,repository}.ts
  migrations/
```

```ts
type PhotoUploaded = {
  eventId: string;
  photoId: string;
  userId: string;
  version: 1;
};

async function completeUpload(photoId: string, userId: string) {
  const object = await storage.head(originalKey(photoId), { timeoutMs: 3000 });
  validateObject(object); // size, content type, checksum

  await db.transaction(async tx => {
    const photo = await tx.photos.markUploadedIfPending(photoId, userId);
    if (!photo) return; // repeat completion request is safe (E2)
    await tx.outbox.insert({
      eventId: uuidv7(),
      type: "PhotoUploaded",
      aggregateId: photoId,
      payload: { photoId, userId, version: 1 },
    }); // D3: state and event commit together
  });
  return { status: 202, photoId };
}

async function processUploaded(event: PhotoUploaded) {
  if (await steps.isComplete(event.eventId)) return; // duplicate delivery
  const original = await storage.read(originalKey(event.photoId));
  await scanner.scan(original); // D4: fail closed on scanner error
  const clean = await image.stripExifAndNormalize(original);
  const assets = await image.makeThumbnails(clean);
  await storage.writeDeterministicAssets(event.photoId, clean, assets);

  await db.transaction(async tx => {
    await tx.assets.upsert(event.photoId, assets);
    await tx.photos.markComplete(event.photoId);
    await tx.outbox.insertCompletionOnce(event.photoId, event.userId);
  });
  await queue.ack(event.eventId); // only after durable results and state
}
```

Outbox dispatcher retries publish with bounded exponential backoff and jitter, then alerts on
age. Consumers have timeouts and bounded retries; poison events go to a dead-letter queue.
Production wiring, scanner implementation, object-store multipart details, and migration SQL
are omitted here; use managed SDK adapters and parameterized PostgreSQL queries.

## 12. EVOLUTION

At 10x the holiday burst, arrivals become 58 photos/s and processing reaches about 174 stage
attempts/s. First increase worker concurrency and queue capacity, then measure PostgreSQL
state-write latency and object-store throughput. Partition processing by `photo_id` only if
measured DB or queue limits require it; do not shard preemptively.

Revisit this design when:

- Measured derivative size materially differs from A4.
- Queue age exceeds A3’s processing target despite added workers.
- Retention exceeds five years or regional recovery becomes a requirement.
- A processing step needs GPU/large-memory workers or a distinct security boundary.
- Product requires resumable uploads, shared albums, or deletion propagation to backups.

Open questions with defaults used: target cloud provider is unspecified, so mapping is neutral;
photo retention is assumed five years; holiday burst is treated as a full day at 10x.
