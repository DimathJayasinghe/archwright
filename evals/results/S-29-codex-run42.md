<!-- scenario: S-29 | agent: codex | variant: skill | run: 42
     date: 2026-12-26 | exit: 0 | seconds: 103 | skill: 6cb5adf
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 42, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 103.0, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:45:09Z", "variant": "skill"} -->

Mode: greenfield design. Depth: standard. Scale tier: small-to-medium ingestion, bursty media processing.
Platform: Node.js and PostgreSQL, with managed object storage and a durable managed queue.

SUMMARY
- Keep photo bytes in private object storage; PostgreSQL owns metadata and processing state.
- Accept uploads directly to storage, then process them asynchronously through an idempotent worker.
- Use one Node.js codebase with clear modules and a queue boundary; split services only when scaling
  or ownership needs justify it.

Follows: modular monolith with event-driven background work, transactional outbox, at-least-once
delivery with idempotent consumers, private object storage, and SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                  Target or measure
 F1  func   accept photo uploads                         resumable upload; 5 MB average (A2)
 F2  func   scan, strip EXIF, make thumbnails             all required before ready
 F3  func   notify user when processing finishes          push after ready or terminal failure
 N1  durab  do not lose acknowledged uploads              metadata + object durable before 201
 N2  perf   absorb holiday burst                          10x normal upload volume (A3)
 N3  sec    keep user photos private                      owner authorization on every read
 N4  ops    keep it operable by three engineers            managed queue and storage; few deployables
```

Non-goals: shared albums, photo editing, face recognition, cross-region active-active processing.

Assumptions:

```text
A1  50,000 photos/day is sustained normal volume.
A2  average original size is 5 MB (decimal); enforce a configurable upload cap.
A3  holiday burst is 10x normal volume, sustained for a day for sizing.
A4  thumbnails add 10% to original bytes in aggregate; verify from real images.
A5  processing completion target is p95 within 5 minutes during normal load.
A6  push is best effort; app can fetch current status if push delivery fails.
A7  one region, three availability zones; regional disaster recovery is restore-based.
```

## 2. NAPKIN MATH

```text
 photos/day       : 50,000; burst = 50,000 x 10 = 500,000 photos/day (A1, A3)
 average arrivals : 50,000 / 86,400 = 0.58 photos/s
 burst arrivals   : 500,000 / 86,400 = 5.8 photos/s sustained
 average ingress  : 50,000 x 5 MB / 86,400 = 2.9 MB/s
 burst ingress    : 500,000 x 5 MB / 86,400 = 29 MB/s; clients upload to object storage
 annual originals : 50,000 x 365 x 5 MB = 91.25 TB/year, before replication (A1, A2)
 annual thumbs    : 91.25 TB x 10% = about 9.1 TB/year (A4)
 burst work queue : 500,000 jobs/day; workers must finish at least 5.8 jobs/s to avoid
                    growing the queue during a sustained burst
```

This is modest event volume. The large resource is retained media storage, not PostgreSQL writes or
queue throughput. The 10x burst requires elastic worker capacity and upload bandwidth; the queue
absorbs short spikes, but cannot compensate for workers that stay below incoming rate all day.

## 3. ARCHITECTURE

```text
 Mobile / Web
   │ 1 create upload (sync)       │ 3 upload bytes (direct, sync)
   ▼                              ▼
 Node.js API ─────────────────▶ Private object storage
   │ 2 DB row + outbox (sync)       │
   ▼                                │ 4 complete upload (sync)
 PostgreSQL ◀───────────────────────┘
   │ 5 outbox relay (async)
   ▼
 Durable queue ──6 async──▶ Node.js processor workers
                                  │ 7 scan, strip, thumbnails
                                  ▼
                           Private object storage
                                  │ 8 state + outbox (sync)
                                  ▼
                              PostgreSQL
                                  │ 9 outbox relay (async)
                                  ▼
                         Push notification provider
                                  │
                                  ▼
                               User app
```

The worker acknowledges a queue message only after the processing state and completion event are
durably recorded. All object keys are private and scoped to an owner and photo ID. The app reads
metadata through the API and obtains short-lived signed URLs for ready derivatives.

Communication map:

```text
 Edge                              Mode       Why
 App -> API                        sync       authorize and create upload session
 App -> object storage             sync       move large bytes off API servers
 API -> PostgreSQL                 sync       record upload intent and outbox atomically
 Outbox relay -> queue             async      durable handoff; duplicate publication is allowed
 Worker -> object storage          sync       scan and create derived objects
 Worker -> PostgreSQL              sync       idempotent state transitions and completion outbox
 Outbox relay -> push provider     async      notification does not block photo processing
```

## 4. DATA MODEL AND API

```text
 photos(
   id uuid PK, owner_id uuid, state, original_key, checksum, byte_size,
   mime_type, created_at, completed_at, failure_code, version
 )
 UNIQUE(original_key)
 INDEX(owner_id, created_at DESC, id)

 upload_sessions(
   id uuid PK, photo_id uuid FK, expires_at, expected_size, expected_checksum,
   state, created_at
 )
 INDEX(expires_at) WHERE state = 'pending'

 photo_derivatives(
   photo_id uuid FK, kind, object_key, byte_size, checksum, created_at,
   PRIMARY KEY(photo_id, kind)
 )

 outbox(
   id uuid PK, event_type, aggregate_id, payload jsonb, created_at,
   published_at, attempts
 )
 INDEX(created_at) WHERE published_at IS NULL

 notification_deliveries(
   event_id uuid, provider, state, attempts, last_error, updated_at,
   PRIMARY KEY(event_id, provider)
 )
```

Photo states: `awaiting_upload -> queued -> processing -> ready`; a permanent scan or validation
failure ends in `rejected`. Transient processing errors remain retryable. Status changes use a
conditional update on `state` and `version` so duplicate or stale jobs cannot move a photo backward.

Endpoint cards:

```text
POST /v1/photos
  Auth: user token. Body: expected_size, expected_checksum, mime_type?
  Result: 201 {photo_id, upload_url, expires_at}
  Effect: create photo + upload session; return a short-lived signed upload URL.

POST /v1/photos/{id}/complete
  Auth: owner. Result: 202 {photo_id, state: "queued"}
  Effect: verify object exists and matches size/checksum; transactionally update photo and insert
          PhotoUploaded into outbox. Idempotent for the same photo.

GET /v1/photos/{id}
  Auth: owner. Result: current state and derivative kinds; signed URLs only when ready.

GET /v1/photos?before=...&limit=...
  Auth: owner. Keyset pagination by created_at and id.
```

An expired upload session is rejected and cleaned up. Clients retry completion safely. API responses do
not expose storage bucket names or permanent object URLs.

Events:

```text
PhotoUploaded {event_id, photo_id, owner_id, original_key, checksum, schema_version}
PhotoReady    {event_id, photo_id, owner_id, derivative_kinds, schema_version}
PhotoRejected {event_id, photo_id, owner_id, failure_code, schema_version}
```

The event ID is the deduplication key. Consumers accept additive fields and ignore events for a photo
whose state/version has already advanced.

## 5. REQUEST FLOWS

Upload and enqueue:

```text
App          API          PostgreSQL       Object storage
 | POST       |                |                  |
 |----------->| insert photo,  |                  |
 |            | session, outbox|                  |
 |            |--------------->|                  |
 |<-----------| signed URL     |                  |
 | PUT bytes directly ---------------------------->|
 | POST complete              |                  |
 |----------->| HEAD/checksum -------------------->|
 |            | update queued + outbox             |
 |            |--------------->|                  |
 |<-----------| 202            |                  |

Outbox relay     Queue
     | publish event |
     |-------------->|
```

Processing and notification:

```text
Queue         Worker       Object storage      PostgreSQL       Push provider
  | deliver      |                |                 |                 |
  |------------->| download       |                 |                 |
  |              |--------------->|                 |                 |
  |              | scan, strip EXIF, create thumbnails               |
  |              | put derivatives|                 |                 |
  |              |--------------->|                 |                 |
  |              | set ready + PhotoReady outbox    |                 |
  |              |--------------------------------->|                 |
  | ack          |                                  |                 |
  |<-------------|                                  |                 |
  |                                              relay publishes      |
  |                                                  |--------------->|
  |                                                  | delivery result|
  |                                                  |<---------------|
```

The processor writes derivatives under deterministic versioned keys. On retry it can overwrite the
same output safely, then commit `ready` and its outbox event in one PostgreSQL transaction. A photo is
not visible as ready until all required derivatives exist and the scan passed.

## 6. DECISIONS

```text
D1  Direct-to-object-storage uploads
    Context   : 29 MB/s burst ingress and 5 MB average photos (A2, A3)
    Options   : (a) stream through API servers  (b) short-lived signed upload URL
    Chosen    : (b)
    Because   : API servers handle authorization and metadata, not media bandwidth; uploads can retry
                without pinning API connections
    Gave up   : a single hop and centralized byte-level request logging
    Revisit if: clients cannot use signed uploads or upload validation requires inline transformation

D2  PostgreSQL transactional outbox plus a managed queue
    Context   : upload and completion events must survive process crashes (F1, N1)
    Options   : (a) publish directly after DB commit  (b) outbox relay  (c) poll photos table only
    Chosen    : (b)
    Because   : the photo state and event row commit together; relay retries publication at least once
    Gave up   : outbox cleanup and relay operations, and possible duplicate queue messages
    Revisit if: multiple independent consumers need replayable history or throughput exceeds measured
                queue/relay capacity; then assess a retained event log

D3  One idempotent processing job per photo
    Context   : scan, EXIF stripping, and thumbnails are required for each photo (F2)
    Options   : (a) one job per photo  (b) separate queue and service per processing stage
    Chosen    : (a), in one worker module with explicit stage checkpoints
    Because   : 500,000 jobs/day at burst is only 5.8 jobs/s; one job is simpler for three engineers
    Gave up   : independent autoscaling of each stage
    Revisit if: profiling shows one stage consumes over 70% of worker time or blocks queue progress

D4  Best-effort push, durable photo state
    Context   : notify on completion, with a small team (F3, A6)
    Options   : (a) call push provider in worker before ack  (b) separate notification delivery from
                photo processing using a completion outbox event
    Chosen    : (b)
    Because   : provider delays and outages do not cause expensive image work to rerun; status remains
                available through GET
    Gave up   : immediate guaranteed push and exactly-once push delivery
    Revisit if: product requires a contractual notification delivery target or in-app unread history
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component            Copies       Zones       Failover              Tested       SPOF? Fix / accepted risk
API                  2+           3           health checks         kill test    no
PostgreSQL           primary+HA   3           managed promotion     drill        no
Object storage       managed      provider    provider durability   verify       no
Queue                managed      provider    provider              verify       no
Outbox relay         2            3           lease takeover        kill test    no
Processor workers    2+           3           queue redelivery      kill test    no
Push provider        1 provider   external    retry then stop       outage test  yes  push delayed; GET state
Region               1            -           restore elsewhere     restore      yes  accepted for initial NFRs
On-call              3 engineers  -           rotation/runbooks     exercise     yes  small team; keep service simple
```

```text
 # Component          Failure                  Effect                    Detect             Mitigate
 1 Object storage     slow or unavailable      upload/processing stalls  PUT and GET errors  retry; keep session
                                                                                               pending; backpressure
 2 PostgreSQL         failover or full disk     API and state writes stop DB health, disk     HA, PITR, capacity alerts
 3 Queue              unavailable              jobs wait in outbox       outbox age          relay retries; bound retry
 4 Worker             crash or poison image     retry loop or stuck job  age, DLQ count      timeout, retry cap, DLQ
 5 Push provider      slow or unavailable      user misses prompt        delivery errors     retry with cap; GET state
 6 Bad deployment     corrupt output/state     affected photos wrong     error and audit     canary; roll back; reprocess
```

Residual risk: one-region loss interrupts uploads and processing until restore. This is an accepted
initial trade-off; cross-region recovery needs a product RTO and media replication budget.

Edge cases:

```text
 ID  Case                    Handling
 E1  Duplicate completion     unique photo ID + conditional state update; emit one logical event
 E2  Object arrives, API dies cleanup reconciles storage with pending sessions; expire or enqueue
 E3  Worker dies after output  deterministic keys; retry resumes and commits state idempotently
 E4  Push token invalid        mark delivery terminal; user can still query photo state
 E5  User deletes mid-process tombstone/version check; worker stops publishing ready derivatives
```

## 8. SECURITY AND ABUSE

```text
 Threat                         Control
 Cross-user photo access        owner check in API; signed URLs short-lived and object-scoped
 Malicious or malformed image   verify magic bytes and dimensions; sandbox scanner/decoder; CPU and
                                memory limits; reject decompression bombs
 Malware in original            scan before marking ready or serving derivatives; quarantine failures
 EXIF privacy leak              strip location and all EXIF from derivative outputs; verify output
 Upload abuse                   per-account/IP quotas, size and rate caps, expiring upload sessions
 Credential compromise          workload identity, least privilege, encrypted transport and storage
```

Keep originals private too. If the product promises an EXIF-stripped backup, strip the original before
long-term storage or delete it after processing; retaining an untouched original preserves metadata.
Decide that product policy explicitly.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run a managed PostgreSQL HA instance, private versioned object storage, a managed durable queue, and
Node.js API/worker containers across three zones. Keep the API and worker in one repository and deploy
as separate process types. Use workload identity, private networking where supported, and a connection
pooler if autoscaling could exceed PostgreSQL connection capacity. Verify current provider limits,
region support, service durability, and prices before choosing vendors.

Data protection:

```text
 Data             Method                         RPO            RTO        Tested
 PostgreSQL       automated backup + PITR        5 minutes      1 hour     quarterly restore
 Photo objects    versioning + separate account  1 hour         1 day      quarterly sample restore
 Outbox/queue     rebuild from PostgreSQL        5 minutes      1 hour     replay drill
 Config           version-controlled IaC         last commit    1 hour     rebuild drill
```

Keep an encrypted immutable backup in a separate account; make deletion and key destruction harder
than normal application operations. Cost is driven mainly by retained originals, derived bytes,
download egress, object version retention, and worker CPU for image decoding and scanning.

## 10. OPERATIONS

```text
 SLI / alert                  Target or trigger
 Upload API availability      99.9% monthly; alert on 5-minute error budget burn
 Upload completion latency    p95 < 2 s excluding client-to-storage transfer (A5)
 Processing completion       p95 < 5 min normal volume; queue age is the main signal (A5)
 Queue oldest message age     warn > 2 min; page > 10 min during normal volume
 Outbox oldest unpublished    page > 1 min; check relay, DB locks, and broker health
 Worker failures              alert on retry rate and any DLQ growth
 PostgreSQL                   alert on connection saturation, disk < 20%, lag, lock waits
 Storage                      alert on capacity trend, upload failures, unexpected egress
 Push delivery                track accepted/failed by provider; do not block processing
```

Roll out schema additively: create tables and indexes, deploy dual-compatible code, then enable worker
consumption. Canary worker changes on a small queue share. Keep a reprocess command by photo ID and a
reconciler for stale `awaiting_upload`, `queued`, and `processing` records. Run a quarterly restore
drill and a holiday burst rehearsal before the seasonal peak.

## 11. CODE SKELETON

```text
src/
  api/photos.ts                 # upload session, completion, status
  photo/domain.ts               # state machine and validation
  photo/repository.ts           # PostgreSQL queries
  processing/consumer.ts        # queue handler, retry and DLQ policy
  processing/pipeline.ts        # scan -> strip -> thumbnails
  notifications/consumer.ts     # push delivery and token handling
  infrastructure/
    postgres.ts
    object-storage.ts
    queue.ts
    push-provider.ts
    outbox-relay.ts
migrations/
  001_photo_state_and_outbox.sql
```

Resilience-critical interfaces and transaction boundary:

```ts
type PhotoUploaded = {
  eventId: string;
  photoId: string;
  ownerId: string;
  originalKey: string;
  checksum: string;
  schemaVersion: 1;
};

interface PhotoRepository {
  markQueuedAndOutbox(photoId: string, expectedVersion: number): Promise<boolean>;
  claimProcessing(photoId: string): Promise<"claimed" | "already_done" | "retry_later">;
  markReadyAndOutbox(
    photoId: string,
    derivatives: Array<{ kind: string; key: string; checksum: string }>
  ): Promise<void>;
  markRejectedAndOutbox(photoId: string, failureCode: string): Promise<void>;
}

interface MediaStore {
  head(key: string): Promise<{ size: number; checksum: string }>;
  get(key: string, timeoutMs: number): Promise<Readable>;
  put(key: string, body: Readable, timeoutMs: number): Promise<void>;
}

async function processPhoto(event: PhotoUploaded): Promise<void> {
  const claim = await photos.claimProcessing(event.photoId); // D3: state/version guard
  if (claim === "already_done") return;                       // duplicate delivery is safe

  const input = await media.get(event.originalKey, 30_000);
  await scanner.scan(input, { timeoutMs: 60_000 });            // bounded dependency call
  const clean = await exif.strip(input);                       // no network in DB transaction
  const outputs = await thumbnails.create(clean);
  for (const output of outputs) {
    await media.put(output.key, output.body, 60_000);           // deterministic versioned key
  }
  await photos.markReadyAndOutbox(event.photoId, outputs);     // D2: atomic state + event
}
```

Worker retries use exponential backoff with jitter and a maximum attempt count; permanent validation
and malware failures go to `rejected`, while infrastructure failures go to the dead-letter queue and
alert. The scanner and image decoder run with CPU, memory, and execution limits.

## 12. EVOLUTION

At 10x beyond the stated holiday burst, arrivals reach 58 photos/s and about 290 MB/s ingress. First
measure object-store request and bandwidth limits, worker CPU per photo, and PostgreSQL outbox/metadata
write latency. Add worker capacity and queue partitions only when measurements show a bottleneck;
partition workers by photo ID if ordering or noisy users become a problem.

Revisit decisions when:

- Processing p95 exceeds 5 minutes for 15 minutes at normal volume.
- Oldest queue age grows during the holiday burst despite scaling workers.
- PostgreSQL outbox polling or connection use competes with photo metadata queries.
- A processing stage uses over 70% of worker time.
- Users require strict notification delivery or multi-region recovery.

Open product question: should the untouched original be retained, or should EXIF be removed from the
stored original as well as all derivatives?
