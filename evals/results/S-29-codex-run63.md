<!-- scenario: S-29 | agent: codex | variant: skill | run: 63
     date: 2026-12-26 | exit: 0 | seconds: 114 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 63, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 113.8, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:53:41Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard. Platform: cloud-neutral, with a compact
AWS/Azure/Google Cloud mapping.

SUMMARY
- One Node.js codebase runs the API and background workers; PostgreSQL owns photo and job
  state, while object storage holds image bytes.
- Clients upload directly to private quarantine storage. A durable queue drives scanning,
  EXIF removal, thumbnail generation, and notification delivery.
- At the holiday burst, the system receives about 5.8 photos/s and 29 MB/s. A queue absorbs
  short spikes; worker capacity and upload limits bound sustained overload.

Follows: modular monolith, transactional outbox, at-least-once delivery with idempotent
handlers, quarantine-before-release, and object storage for media.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                              Target or measure
 F1  func   accept a photo and return upload status  direct upload; API avoids image bytes
 F2  func   scan, strip EXIF, create thumbnails      asynchronous; visible completion state
 F3  func   notify owner when processing finishes    push after durable completion
 N1  durab  accepted uploads survive process restart object storage + DB state; recoverable jobs
 N2  scale  handle holiday burst                     10x daily volume; queue age monitored
 N3  secur  keep unsafe or cross-user photos private quarantine until scan passes
 N4  ops    fit a three-engineer team                managed queue, DB, object storage
```

Assumptions: A1: average is 50,000 photos/day at 5 MB each; holiday peak means 10x the
daily rate sustained for a day. A2: one sanitized original and two thumbnails are retained;
thumbnail bytes add about 5% to original size. A3: completion target is within 10 minutes
under normal load; notification-provider outages may delay push. A4: one region with
multiple availability zones is acceptable; no regional disaster SLO was supplied.

Non-goals: photo editing, shared albums, public links, global active-active writes, and
instantaneous processing during a provider outage.

## 2. NAPKIN MATH

```text
 Photos average       : 50,000 / 86,400 s             = 0.58 photos/s
 Holiday peak         : 500,000 / 86,400 s            = 5.8 photos/s
 Ingress average      : 50,000 x 5 MB / 86,400 s      = 2.9 MB/s
 Ingress holiday      : 500,000 x 5 MB / 86,400 s     = 29 MB/s
 Daily original bytes : 50,000 x 5 MB                 = 250 GB/day
 Yearly originals     : 250 GB x 365                  = 91.25 TB/year
 With thumbnails      : 91.25 TB x 1.05               = about 96 TB/year
 Rows per year        : 50,000 x 365                  = 18.25M photo rows
```

These are decimal storage estimates before object versions, replication, backups, and metadata.
The upload path needs about 29 MB/s of sustained holiday ingress capacity, plus protocol
overhead. Storage retention and cross-region backup policy are major cost choices. This rate
does not justify Kafka or database sharding; it does justify object storage and asynchronous
processing.

## 3. ARCHITECTURE

```text
                         1 create upload
 Client ───────────────────────────────▶ Node API (modular monolith)
   │                                            │
   │ 2 signed upload URL                        │ 3 DB transaction:
   ◀────────────────────────────────────────────┤   photo + outbox
   │                                            ▼
   │ 4 PUT bytes                         PostgreSQL (HA)
   ▼                                            │
 Quarantine object storage ◀────────────────────┘ 4a outbox relay
   │                                                   │
   │ 5 object-created / finalize event                 ▼
   └──────────────────────────────────────────────▶ Durable queue
                                                       │
                                  6 scan → sanitize → thumbnails
                                                       ▼
                         Private clean object storage + PostgreSQL
                                                       │
                                  7 photo.ready event via outbox
                                                       ▼
                                              Notification queue
                                                       │
                                              8 push provider
                                                       ▼
                                                     Client
```

Arrows: 1–3 are HTTPS/SQL; 4 is a short-lived signed object upload; 4a and 5–7 are
asynchronous, at-least-once messages; 8 is an HTTPS provider call. The object-created event
is a wake-up signal, not the only record of work: a reconciler finds uploaded photos that
were not enqueued.

Communication map:

```text
#   From -> To                Style   Protocol        Timeout/retry       Failure
C1  Client -> API             sync    HTTPS JSON      5 s; client retry   retry by key
C2  Client -> quarantine      sync    signed PUT      URL TTL; resume     reissue URL
C3  API -> PostgreSQL         sync    SQL             2 s; bounded        503; no URL
C4  Outbox -> work queue      async   queue API       retry with jitter   keep outbox row
C5  Worker -> object store    sync    signed/IAM API  10 s; bounded       retry job
C6  Worker -> PostgreSQL      sync    SQL             2 s; bounded        retry job
C7  Worker -> push provider   async   HTTPS           5 s; bounded        retry/DLQ
```

## 4. DATA MODEL AND API

Access patterns: list a user’s photos by creation time; load processing state by photo ID;
claim a job by photo ID and stage; find old pending uploads and stale jobs for reconciliation.

```text
photos(
  id UUIDv7 PK, user_id, status, expected_size, mime_type, checksum,
  quarantine_key, clean_key, created_at, completed_at, failure_code
)
photo_assets(photo_id FK, kind, object_key, width, height, bytes, PK(photo_id, kind))
processing_jobs(photo_id, stage, status, attempts, available_at, lease_until,
                last_error, UNIQUE(photo_id, stage))
outbox(id UUIDv7 PK, aggregate_id, event_type, payload, created_at, sent_at)
notification_deliveries(photo_id, kind, status, provider_key, attempts,
                        UNIQUE(photo_id, kind))
```

Indexes: `(user_id, created_at DESC, id)` for keyset photo listing; partial index on
`processing_jobs(available_at)` for due work; partial index on unfinished outbox rows.
Use tenant-scoped queries on every photo lookup. Keep only metadata and object keys in
PostgreSQL, never image bytes.

```text
POST /v1/photos
  {filename?, size, content_type, checksum?} -> 201 {photo_id, upload_url, expires_at}

POST /v1/photos/{id}/complete
  {checksum?} -> 202 {photo_id, status:"pending"}

GET  /v1/photos/{id} -> 200 {status, assets[]} | 404
GET  /v1/photos?cursor=... -> 200 {items, next_cursor}
```

Upload URLs are short-lived and limited to one generated key, expected size range, and
allowed content types. `complete` verifies ownership, object existence, and recorded size;
it is idempotent. Do not trust the client MIME type. The worker checks file signatures,
dimensions, and decompression limits.

Feature sheet:

```text
Feature F1/F2: Back up and process a photo
Actors     : authenticated user; processing worker
Rules      : only clean, sanitized assets become readable; each stage is idempotent
States     : awaiting_upload -> pending -> scanning -> processing -> ready
             scanning/processing -> failed; unsafe -> rejected
Events     : photo.uploaded, photo.scanned, photo.ready, photo.rejected
Jobs       : scan; sanitize and thumbnail; send completion push
Edge cases : duplicate completion, partial upload, duplicate/out-of-order event,
             poison image, worker crash, push outage
```

## 5. REQUEST FLOWS

Create and upload:

```text
Client           API             PostgreSQL      Object store
  │ POST photo     │                  │                 │
  │───────────────▶│ insert pending   │                 │
  │                │ + outbox row     │                 │
  │                │─────────────────▶│                 │
  │                │◀─────────────────│                 │
  │◀ upload URL ───│                  │                 │
  │ PUT bytes ──────────────────────────────────────────▶│
  │ POST complete  │                  │                 │
  │───────────────▶│ HEAD/check key ───────────────────▶│
  │                │ mark pending; outbox if needed     │
  │◀ 202 ──────────│                  │                 │
```

Processing and notification:

```text
Queue       Worker         PostgreSQL       Object store      Push provider
  │ job       │                 │                 │                  │
  │──────────▶│ claim stage     │                 │                  │
  │           │───────────────▶│                 │                  │
  │           │ fetch quarantine bytes ─────────▶│                  │
  │           │ scan; reject or sanitize EXIF; generate thumbnails  │
  │           │ write clean assets ─────────────▶│                  │
  │           │ transaction: assets + ready + outbox                │
  │           │───────────────▶│                 │                  │
  │◀ ack ─────│                 │                 │                  │
  │ photo.ready event ─────────▶ notification worker                │
  │           │                 │                 │ send push ──────▶│
```

The worker acknowledges only after the stage result and next-stage outbox event are
durable. For scanning and image operations, use a lease so a crashed worker’s job becomes
claimable again. Notification delivery is best effort with retries; `ready` remains durable
even if push is delayed. Clients can poll `GET` or refresh on app foreground.

## 6. DECISIONS

```text
D1  Modular monolith with separate worker process
    Context   : N4; one team owns API and processing
    Options   : (a) separate services per stage  (b) one codebase, API and worker roles
    Chosen    : (b)
    Because   : 3 engineers and 5.8 photos/s peak do not require independent team ownership
    Gave up   : independent deployments and per-stage language choices
    Revisit if: teams or release cadence split by stage -> extract that stage

D2  Direct upload to object storage
    Context   : F1, N1; 29 MB/s holiday ingress of 5 MB files
    Options   : (a) proxy uploads through API  (b) signed direct uploads
    Chosen    : (b)
    Because   : API instances avoid relaying roughly 29 MB/s during the assumed holiday day
    Gave up   : upload flow has a temporary state and requires orphan cleanup
    Revisit if: clients cannot safely use signed uploads -> add a resumable upload gateway

D3  Managed work queue plus PostgreSQL outbox
    Context   : F2, N2; slow media processing and 10x burst
    Options   : (a) queue directly after DB write  (b) outbox relay to managed queue
    Chosen    : (b)
    Because   : DB state and intent to enqueue commit together, avoiding lost dual writes
    Gave up   : outbox relay, polling, and duplicate messages to handle
    Revisit if: several independent consumers need replayable history -> evaluate event log

D4  PostgreSQL as workflow state; at-least-once processing
    Context   : N1; a job can crash between object writes and DB update
    Options   : (a) queue is state of record  (b) DB stage rows plus idempotent workers
    Chosen    : (b)
    Because   : existing PostgreSQL is the team’s known durable state store; retries use
                UNIQUE(photo_id, stage) and deterministic object keys
    Gave up   : queue and DB can temporarily disagree; reconciliation is required
    Revisit if: DB job writes or polling exceed 20% of primary DB load -> move job state

D5  Keep sanitized original and thumbnails; discard quarantine copy
    Context   : photo backup plus EXIF stripping; privacy and recovery
    Options   : (a) retain raw upload  (b) retain sanitized original only
    Chosen    : (b), assumption A2
    Because   : stripped metadata is the deliverable; raw retention preserves location data
    Gave up   : user cannot recover original EXIF; quarantine is temporary
    Revisit if: product requires exact original preservation -> explicit opt-in and retention policy

D6  Push after ready state commits
    Context   : F3; notification must follow successful processing
    Options   : (a) push inside worker before commit  (b) outbox event after commit
    Chosen    : (b)
    Because   : push failure cannot roll back durable `ready` state or cause false completion
    Gave up   : push can be delayed or duplicated; delivery key and client dedupe are needed
    Revisit if: product requires guaranteed user-visible delivery -> add provider receipt tracking
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies / zones       Failover             Tested       SPOF?  Fix or risk
API                2+ / 2               health checks        instance kill no
PostgreSQL         primary + standby/2   managed promotion    drill        no
Object storage     provider managed     provider mechanism   verify docs  risk   region outage
Work queue         provider managed     provider mechanism   verify docs  no
Outbox relay       2 / 2                 lease-based claim    kill test    no
Workers            2+ / 2               queue redelivery     kill test    no
Push provider      1 provider            retries and poll     outage test  yes    delayed push
Region             1                     restore elsewhere    restore test yes    accepted A4
On-call knowledge  3 engineers           runbooks/rotation    game day     risk   bus factor
```

Provider replication and failover semantics must be verified for the chosen cloud. The table
assumes managed multi-zone PostgreSQL and queue; if the selected plan lacks them, availability
is lower. A4 accepts region loss; multi-region recovery is a later decision.

```text
# Component       Failure                    Effect                     Detect                 Mitigation
1 PostgreSQL      down or failover            API state writes pause     DB health / 5xx        managed standby; retry
2 Queue           down                        jobs wait in outbox        relay errors, age      outbox retains intent
3 Worker          crash during stage          duplicate stage attempt    lease age              deterministic outputs
4 Object storage  upload incomplete           photo stuck pending        pending age            expire URL; cleanup
5 Push provider   timeout / 429               notification delayed       delivery age / errors  bounded retry; poll state
6 Holiday burst   queue age rises              completion misses A3       oldest job age         scale workers; cap intake
7 Poison file     decoder or scanner fails     one photo stalls           attempts/DLQ           quarantine, reject, alert
```

Edge cases:

```text
#  Case                                  Handling
E1  Client retries create or complete    Idempotency-Key; return same photo and URL state
E2  Upload URL expires or upload is cut  Reissue URL for same quarantine key; expire stale row
E3  Event is duplicated or reordered     Stage/version check; unique stage row; ignore stale event
E4  Worker crashes after object write    Deterministic keys; retry verifies checksum and resumes
E5  Malformed/decompression-bomb image   Pixel/dimension limits, sandboxed decoder, reject
E6  Push sent but worker times out       Stable provider key where supported; client dedupes
E7  User deletes photo during processing Cancel/version check before publishing clean assets
```

## 8. SECURITY AND ABUSE

Use OIDC-based authentication; authorize every photo by `user_id`. Keep quarantine and clean
buckets private, use scoped short-lived upload/download URLs, encrypt in transit and at rest,
rate-limit per account and device, scan before release, isolate parsers, cap bytes and decoded
pixels, and audit admin access. Do not log signed URLs, image contents, or EXIF.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run the Node API and workers as managed containers or application services across two or more
zones; run PostgreSQL with managed standby and connection limits. Keep a separate queue per
priority if interactive processing must not be starved by bulk work. Verify current service
names, regions, quotas, failover behavior, and pricing against vendor docs before launch.

```text
Role               AWS                    Azure                    Google Cloud
API / worker       ECS / App Runner       Container Apps           Cloud Run
PostgreSQL         RDS PostgreSQL         Azure Database for PG    Cloud SQL for PG
Object storage     S3                     Blob Storage              Cloud Storage
Work queue         SQS                    Service Bus queue         Cloud Tasks / Pub/Sub
Push               SNS or provider API   provider API              provider API
Secrets            Secrets Manager        Key Vault                 Secret Manager
```

Data protection plan (targets assumed; validate against retention and budget):

```text
Data class       Store              Backup / recovery              RPO       RTO    Test
Photo assets     object storage     versioning + separate-account  1 hour    4 h    sample restore
                                    immutable copy
Metadata/jobs    PostgreSQL         PITR + encrypted backup         5 min     1 h    restore drill
Outbox/queue     PostgreSQL/queue   outbox is source; rebuild queue  5 min     1 h    replay drill
Config/secrets   repo/secret store IaC + secret recovery procedure  0         2 h    rebuild
```

Keep a documented deletion policy: delete clean and quarantine objects, metadata, derivatives,
and push tokens; let immutable backups expire on their stated schedule. Provider object version
retention must not silently defeat user deletion policy.

## 10. OPERATIONS

```text
SLI/SLO : API create/status success >= 99.9% monthly; normal-load processing p95 <= 10 min
Alert   : oldest work item > 5 min for 10 min; DLQ nonzero; outbox age > 1 min;
          DB disk < 20% free; object upload failures > 2% for 5 min
Watch   : upload rate/bytes, queue depth and oldest age, stage latency, retries, DLQ,
          DB pool/replication lag, orphan count, push acceptance and failure rate
Rollout : canary worker on a small queue share; expand-and-contract DB migrations;
          rollback worker image while retaining backward-compatible job schema
Runbooks: queue unavailable, DB failover, scanner unavailable, DLQ replay, restore photo,
          erase user data, push provider outage
```

Treat the 10-minute processing target as normal-load only. During a sustained 10x day,
scale workers until queue age approaches the target; if capacity or scanner quotas are
exceeded, return `pending` and show status rather than accepting unbounded work.

## 11. CODE SKELETON

TypeScript-shaped pseudocode; API and worker can be separate entry points from one repository.

```ts
// API: create row and outbox intent in one transaction (D2, D3)
async function createPhoto(userId: string, key: string, input: UploadInput) {
  validateUpload(input); // size/type limits; never trust MIME alone
  return db.transaction(async tx => {
    const prior = await tx.idempotency.find(userId, key);
    if (prior) return prior.response;

    const photo = await tx.photos.insert({
      id: uuidv7(), userId, status: "awaiting_upload",
      expectedSize: input.size, quarantineKey: quarantineKey(userId)
    });
    await tx.outbox.insert({type: "photo.upload_requested", aggregateId: photo.id});
    await tx.idempotency.insert({userId, key, response: photo.id});
    return signUpload(photo); // short-lived, scoped URL
  });
}

// Worker: claim a stage, write deterministic outputs, then commit state + next event (D4)
async function process(job: PhotoJob) {
  if (!(await claimStage(job.photoId, job.stage, leaseSeconds))) return;
  const input = await quarantine.get(job.photoId);
  const scan = await scanner.scan(input);
  if (!scan.clean) return rejectAndRecord(job, scan.reason);

  const clean = stripExif(input);
  const thumbs = await makeThumbnails(clean, [smallSize, largeSize]);
  await cleanStore.putIfAbsent(cleanKey(job.photoId), clean);
  await Promise.all(thumbs.map((t, i) =>
    cleanStore.putIfAbsent(thumbKey(job.photoId, i), t)));
  await db.transaction(async tx => {
    await tx.assets.upsert(job.photoId, assetRows);
    await tx.photos.markReady(job.photoId);
    await tx.outbox.insert({type: "photo.ready", aggregateId: job.photoId});
  });
}
```

The worker’s production implementation needs bounded CPU and memory per decoder, stage-specific
timeouts, checksum verification, and a clear `rejectAndRecord` path. Push delivery uses
`notification_deliveries` with a unique `(photo_id, kind)` key; retries reuse the same provider
idempotency key when supported.

## 12. EVOLUTION

- At 10x beyond the holiday burst: 58 photos/s and 290 MB/s. First measure object-store
  throughput, scanner capacity, worker CPU, and queue age; scale workers and upload limits
  before changing the database.
- If PostgreSQL job polling or outbox traffic is a measurable bottleneck, move queue scheduling
  to the managed queue while retaining PostgreSQL as the photo state source.
- Add a replayable event log only when independent consumers need history or replay beyond the
  outbox and queue.
- Add a second region only when recovery objectives require service during regional failure;
  define conflict, data residency, and deletion behavior first.
