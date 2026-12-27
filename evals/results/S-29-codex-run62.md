<!-- scenario: S-29 | agent: codex | variant: skill | run: 62
     date: 2026-12-26 | exit: 0 | seconds: 115 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 62, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 114.7, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:51:11Z", "variant": "skill"} -->

Greenfield design · Standard depth · Photo backup pipeline

- Uploads go directly to private object storage; the API records ownership and workflow state.
- A managed work queue buffers bursts; Node.js workers scan, strip EXIF, and create thumbnails.
- PostgreSQL tracks each photo and processing step; push is sent only after every step succeeds.

Follows: modular monolith with event-driven workers, transactional outbox, at-least-once
delivery with idempotent consumers, private object storage, and the OWASP file upload
guidance.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                  Target
 F1  func   Upload and back up a photo                   5 MB average
 F2  func   Scan, strip EXIF, and create thumbnails       before photo is ready
 F3  func   Notify user when processing finishes          one logical notification
 N1  scale  Handle ordinary and holiday traffic           50k/day; 10x burst
 N2  durab  Keep acknowledged photo data and state        no silent loss
 N3  secur  Keep untrusted files private until safe        user-scoped access
 N4  ops    Fit a three-engineer team with Node.js/Postgres managed dependencies
```

Non-goals: sharing albums, photo search, editing, and cross-region active-active
processing.

Assumptions:

- A1: “10x burst” means 10 times the daily intake sustained for one day.
- A2: Retain photos for five years; users can request deletion.
- A3: Generate three thumbnails per photo. The worker library’s CPU and memory
  requirements must be measured on representative images.
- A4: A photo is ready only after scan, EXIF removal, and all three thumbnails finish.
- A5: Push provider delivery is best-effort; the app can also show processing status.

## 2. NAPKIN MATH

```text
Average uploads : 50,000 / 86,400 s = 0.58 photos/s
Burst uploads   : 500,000 / 86,400 s = 5.79 photos/s (A1)
Average bytes   : 50,000 x 5 MB / 86,400 s = 2.89 MB/s
Burst bytes     : 500,000 x 5 MB / 86,400 s = 28.94 MB/s
Daily originals : 50,000 x 5 MB = 250 GB/day
Burst originals : 500,000 x 5 MB = 2,500 GB/day
Five-year input : 50,000 x 365 x 5 = 91.25M photos
Original bytes  : 91.25M x 5 MB = 456.25 TB, before replication
Work items      : 50,000 x 4 steps = 200,000/day; burst 2M/day
Burst work rate : 2M / 86,400 s = 23.15 step jobs/s
```

The API should not proxy photo bytes: that would add nearly 29 MB/s at the stated
burst and tie up API connections. The queue smooths the burst, but it cannot remove
the work; size worker concurrency from measured processing time and set a queue-age
limit. Storage growth and any replicas need a retention and cost review before launch.

## 3. ARCHITECTURE

```text
 Mobile app
    │ 1 HTTPS: request upload authorization
    ▼
 Node API (modular monolith) ──2 sync SQL──▶ PostgreSQL
    │                                      (photo state, outbox)
    │ 3 signed upload URL
    ▼
 Private object storage: quarantine
    │ 4 object-created event (async)
    ▼
 Event adapter / outbox relay ──5 async──▶ Managed work queue
                                              │ 6 async, at least once
                                              ▼
                                         Node workers
                                         ├─ scan
                                         ├─ strip EXIF
                                         └─ thumbnails
                                              │ 7 writes
                                              ▼
                                    Private sanitized objects
                                              │
                         Worker ──8 sync SQL─▶ PostgreSQL
                                              │ 9 outbox event
                                              ▼
                                      Managed event topic
                                      ├─ push sender ──▶ Push provider
                                      └─ status API / app polling
```

Communication map:

```text
#  From -> To                  Style  Protocol          Retry / failure
C1  App -> API                 sync   HTTPS JSON        client key; return error
C2  API -> PostgreSQL          sync   SQL pool          timeout; 503; no blind retry
C3  App -> object storage      sync   signed HTTPS PUT  client resumes/retries upload
C4  Storage -> event adapter   async  storage event     dedupe by object version
C5  Relay -> queue             async  outbox / HTTPS    retry; retain unsent outbox
C6  Queue -> worker            async  queue delivery    retry; DLQ after capped attempts
C7  Worker -> object storage   sync   object API        bounded retry; fail job visibly
C8  Worker -> PostgreSQL       sync   SQL pool          transaction; retry idempotently
C9  Outbox -> event topic      async  relay             retry; event ID dedupe
C10 Push sender -> provider    sync   HTTPS             bounded retry; record outcome
```

Arrow numbers match the request flows below. There is no global event ordering;
jobs are keyed by `photo_id` and use a processing generation to reject stale work.

## 4. DATA MODEL AND API

Feature F1/F2: photo intake and processing.

```text
photos(
  id UUID PK,
  user_id UUID,
  upload_key TEXT UNIQUE,
  source_key TEXT,
  generation INT,
  status TEXT,
  scan_status TEXT,
  sanitize_status TEXT,
  thumbnail_status TEXT,
  created_at TIMESTAMPTZ,
  ready_at TIMESTAMPTZ,
  failure_code TEXT
)
```

Store object keys, sizes, checksums, detected content type, and thumbnail dimensions
in a related `photo_assets(photo_id, kind, object_key, checksum, size_bytes)` table.
Index `(user_id, created_at DESC, id)` for the user’s photo list. Enforce access by
`user_id` in every query; object keys are not authorization.

Feature F3: completion notification. Insert `photo.ready` in the outbox in the same
transaction that moves the photo to `ready`. Deduplicate notification records on
`(photo_id, generation, kind)`.

Consistency: PostgreSQL is authoritative for ownership and state. Object storage is
authoritative for bytes. A photo is not downloadable as ready until the sanitized
assets and ready state are committed. Processing and push are eventually consistent.

Endpoint cards:

```text
POST /photos                                               F1, D1
Auth       : signed-in user
Input      : Idempotency-Key; content length and declared type
Steps      : validate quota and limits; create pending photo and upload key;
             return a short-lived signed PUT URL and photo ID
Response   : 201 {photo_id, upload_url, expires_at}
Retry safe : same key and payload returns the same photo/upload session
Errors     : 400 invalid input; 401 unauthenticated; 413 too large;
             429 quota/rate limit; 503 database unavailable

GET /photos/{id}                                           F1, F2, F3
Auth       : owner only
Response   : status, failure code if any, and signed URLs for ready assets
Errors     : 404 if unknown or not owned

POST /photos/{id}/complete                                 F1
Auth       : owner only
Steps      : verify upload object exists; verify size and checksum; mark uploaded;
             insert processing-requested outbox event in the same transaction
Response   : 202 {photo_id, status: "processing"}
```

Workers may also receive storage-created events, but both paths use the same
idempotent transition so a missing client completion call does not strand an upload.

Handler card:

```text
Handler: process photo                                         F2, D2
Trigger    : processing-requested(photo_id, generation)
Steps      : claim current generation; inspect actual file type and dimensions;
             virus scan; reject and quarantine infected or invalid input;
             create EXIF-free normalized image; create three thumbnails;
             write immutable, generation-scoped object keys;
             transactionally record asset rows and completed stage statuses;
             when all stages are complete, set ready and insert photo.ready outbox
Retries    : capped exponential backoff with jitter; then DLQ and visible failure
Idempotent : unique job key (photo_id, generation, stage); deterministic output keys
Ordering   : no global ordering; generation check prevents old work winning
```

## 5. REQUEST FLOWS

Upload:

```text
App             API             PostgreSQL        Object storage
 │─ POST /photos ─▶│                  │                  │
 │                 │─ insert pending ▶│                  │
 │                 │◀─ photo id ──────│                  │
 │◀─ signed URL ───│                  │                  │
 │─ PUT bytes ──────────────────────────────────────────▶│
 │─ POST complete ▶│─ verify object ────────────────────▶│
 │                 │─ status + outbox▶│                  │
 │◀─ 202 ──────────│                  │                  │
```

Processing and notification:

```text
Queue       Worker       Object storage       PostgreSQL       Push sender
 │─ job ─────▶│                 │                   │                 │
 │            │─ read source ─▶│                   │                 │
 │            │─ scan/transform locally            │                 │
 │            │─ write safe assets▶                 │                 │
 │            │─ commit stages + ready + outbox ──▶│                 │
 │            │◀─ committed ───────────────────────│                 │
 │◀─ ack ─────│                 │                   │─ photo.ready ──▶│
 │            │                 │                   │                 │─ push
```

## 6. DECISIONS

```text
D1  Direct-to-object-storage uploads
    Context   : burst upload is 28.94 MB/s (N1)
    Options   : (a) proxy bytes through Node API  (b) signed direct upload
    Chosen    : (b)
    Because   : it keeps photo bytes off API instances and their connection pools
    Gave up   : API cannot inspect bytes inline; post-upload validation is required
    Revisit if: clients cannot use signed uploads -> add a resumable upload gateway

D2  Managed queue with Node workers
    Context   : 23.15 processing step jobs/s at burst (N1, A3)
    Options   : (a) PostgreSQL polling only  (b) managed queue plus workers
    Chosen    : (b)
    Because   : queue depth absorbs bursts and separates retries from API traffic
    Gave up   : queue operations and eventual status; at-least-once duplicates
    Revisit if: sustained oldest-job age exceeds the product target after scaling workers

D3  Modular monolith for API and worker code
    Context   : three engineers; one product and release cadence (N4)
    Options   : (a) split microservices  (b) one Node codebase with modules/processes
    Chosen    : (b)
    Because   : separate API and worker deployments can scale independently without
                requiring a distributed domain split
    Gave up   : some shared release cadence and runtime coupling
    Revisit if: teams or runtime needs diverge enough to justify service ownership

D4  PostgreSQL state plus transactional outbox
    Context   : ready state and completion event must not diverge (F3)
    Options   : (a) write DB then publish directly  (b) write state and outbox atomically
    Chosen    : (b)
    Because   : a crash between database commit and publish otherwise loses the event
    Gave up   : relay, outbox cleanup, and duplicate event handling
    Revisit if: event volume or replay needs exceed the queue/topic’s operational fit
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies        Zones      Failover             SPOF?  Risk / handling
API                2+            2+         health checks        no
PostgreSQL         primary+standby 2        managed promotion    yes    restore/failover drill
Object storage     provider       provider  provider durability   yes    versioning; restore test
Queue/topic        provider       provider  provider             yes    retain outbox; replay
Push provider      1 provider     n/a       retry later          yes    app status remains usable
Region             1             n/a        restore elsewhere    yes    accepted; no active-active
Three-person team  3             n/a        shared runbooks      yes    cross-train; on-call rotation
```

The managed PostgreSQL, storage, queue, and push-provider availability targets must
be checked against the chosen vendors. Region loss remains an accepted risk in this
single-region design.

```text
#  Component       Failure            Effect                 Detect           Mitigate
1  Object storage  slow/unavailable   uploads or outputs lag  error/age alert  retry; keep pending
2  Queue           backlog             ready time rises        oldest age       scale bounded workers
3  Worker          crash/poison file   retry or blocked job    DLQ count        cap retries; quarantine
4  PostgreSQL      failover/slow       state changes pause     DB SLI           managed standby; retry
5  Push provider   timeout/reject      push delayed or missed  send failures    retry; app status fallback
6  Outbox relay    stopped             events stop publishing  unsent age       restart; replay safely
7  Bad deployment  invalid outputs     photos fail processing  failure rate     canary; rollback
```

Top edge cases:

```text
#   Edge case                       Handling
E1  Upload finishes but completion  Storage event and periodic reconciliation
    call is lost                    discover verified unclaimed uploads
E2  Duplicate or late job arrives   Deduplicate stage key; check generation and state
E3  Infected or malformed image     Keep private; quarantine; expose safe failure status
E4  User deletes during processing  Increment generation; delete outputs; stale job no-op
E5  Push accepted but response lost Use provider idempotency where supported; record attempt
```

## 8. SECURITY AND ABUSE

Use short-lived upload URLs, private buckets, TLS and encryption at rest; enforce
per-user quotas and size limits; validate actual file type and dimensions; scan before
serving; strip GPS and other EXIF; isolate parsers in constrained workers; never log
signed URLs or image contents.

## 9. DEPLOYMENT AND CLOUD MAPPING

Use managed containers for the Node API and workers, managed PostgreSQL with a
standby, private object storage, and a managed queue/topic. Keep storage and compute
in one region initially; use separate credentials and least-privilege policies for
API, workers, and relay. Block public bucket access. Verify vendor limits, durability,
service SLAs, object lifecycle behavior, and prices before choosing a provider.

```text
Role                AWS                         Azure
API / workers       ECS or App Runner           Container Apps
PostgreSQL          RDS PostgreSQL              Azure Database for PostgreSQL
Object storage      S3                          Blob Storage
Queue / topic       SQS / SNS                   Service Bus queue / topic
Observability       CloudWatch                  Azure Monitor

Role                Google Cloud
API / workers       Cloud Run
PostgreSQL          Cloud SQL
Object storage      Cloud Storage
Queue / topic       Pub/Sub
Observability       Cloud Monitoring
```

Data protection:

```text
Data           Store          Backup                    RPO       RTO    Tested
Photo bytes    object storage versioning + separate      provider  4 h    restore
                              account/region copy        dependent        drill
Metadata       PostgreSQL     PITR + encrypted isolated  5 min     1 h    restore
                              backup
Outbox/jobs    PostgreSQL +   rebuild queue from outbox  5 min     1 h    replay
               queue          and pending photo state
Config/secrets versioned IaC  separate account backup    0         2 h    rebuild
```

These are proposed recovery targets, not vendor guarantees. Confirm that backup and
replication configuration can meet them. Cost drivers are stored photo bytes and
replicas, image processing CPU, object requests, queue operations, and push sends.
Estimate them using the selected provider’s pricing calculator.

## 10. OPERATIONS

```text
SLIs       : upload authorization success; upload completion; processing age;
             per-stage failures; push acceptance; DB and queue saturation
SLOs       : propose 99.9% upload authorization monthly; 95% ready within 10 min
             under ordinary load; set burst target after a representative load test
Alerts     : oldest queue age, DLQ count, outbox age, processing failure rate,
             storage errors, DB connections and disk, push rejection rate
Rollout    : canary API and worker; expand-and-contract DB migrations;
             version event schemas compatibly; cap worker concurrency
Runbooks   : queue replay, poison-file quarantine, storage reconciliation,
             database failover/restore, push-provider outage
```

The 10-minute processing target is a starting product assumption. A3’s 10× day
delivers about 23 step jobs/s continuously; verify worker throughput and queue age
with representative large and malformed images before committing to it.

## 11. CODE SKELETON

Node.js / TypeScript, framework-neutral:

```text
src/
  api/photos.ts
  domain/photo-state.ts
  adapters/postgres.ts
  adapters/object-storage.ts
  adapters/queue.ts
  workers/process-photo.ts
  workers/send-push.ts
  outbox/relay.ts
```

```ts
type PhotoJob = {
  eventId: string;
  photoId: string;
  generation: number;
  stage: "scan" | "sanitize" | "thumbnail";
};

interface PhotoRepository {
  claimStage(job: PhotoJob): Promise<"claimed" | "done" | "stale">;
  finishStageAndMaybeReady(
    job: PhotoJob,
    result: StageResult
  ): Promise<{ readyEventId?: string }>;
}

async function processPhoto(job: PhotoJob): Promise<void> {
  const claim = await photos.claimStage(job); // unique stage key, D2
  if (claim !== "claimed") return;

  const source = await objects.read(job.photoId, job.generation);
  const result = await runIsolatedStage(job.stage, source);

  await objects.writeImmutable(result.key, result.bytes);
  // One DB transaction stores stage result, ready transition, and outbox (D4).
  await photos.finishStageAndMaybeReady(job, result);
}
```

## 12. EVOLUTION

At 10× the stated holiday burst, intake is about 57.9 uploads/s and four-stage
processing is about 231.5 jobs/s. First measure worker CPU, object-store request
rates, and PostgreSQL connection/write capacity; then scale workers and queue
consumers within database limits. If one user dominates load, introduce per-user
quotas and fair scheduling. Add a second region only when the recovery objective or
residency requirement calls for its extra replication and operational cost.

Open questions, with defaults used above: target cloud platform (neutral design),
retention (five years), and the product’s acceptable processing delay (10-minute
initial target).
