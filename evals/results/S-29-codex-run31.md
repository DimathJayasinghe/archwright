<!-- scenario: S-29 | agent: codex | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 77 | skill: 011ba06
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 76.8, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:32:37Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
Mode: Greenfield design. Depth: standard. Scale tier: small to medium, with a large
holiday burst.

SUMMARY
- Keep the Node.js API and PostgreSQL; put photo bytes in object storage.
- An upload creates a durable work item. A small worker fleet runs scanning, EXIF
  stripping, thumbnailing, then sends a completion push.
- Use at-least-once delivery and idempotent steps. The 10x burst is mostly a queue
  delay problem, not a reason to add Kafka or split into microservices.

Platform: neutral; choose a managed object store and managed queue on your cloud.
All targets below are starting assumptions to validate with the team.

Follows: modular monolith, transactional outbox, at-least-once delivery with
idempotent consumers, bounded retries, and least privilege.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                              Target or measure
 F1  func   accept photo upload                      50,000/day; 10x burst
 F2  func   scan, strip EXIF, make thumbnails         all accepted photos
 F3  func   notify user when processing finishes      success or actionable failure
 N1  durab  do not lose acknowledged uploads          source object + DB record durable
 N2  load   absorb holiday burst                      queued work; bounded processing age
 N3  team   use existing Node.js and PostgreSQL       three engineers

Non-goals: sharing, albums, search, video, collaborative edits.
A1: Assume 5 MB source average, and burst means 500,000 photos in a 24-hour day.
A2: Assume one-year retention; original plus derived images count toward storage.
A3: Assume processing target is p95 under 15 minutes normally and under 24 hours
    during a holiday burst.
A4: Assume thumbnails total 10% of original size. Validate with image formats.
A5: Assume users can retry failed processing and receive notifications via a push
    provider; provider outages may delay notifications.
```

## 2. NAPKIN MATH

```text
normal uploads : 50,000 / 86,400 s             = 0.58 photos/s average
holiday uploads: 500,000 / 86,400 s            = 5.8 photos/s average
holiday bytes  : 500,000 x 5 MB                = 2.5 TB/day, about 29 MB/s average
normal bytes   : 50,000 x 5 MB                 = 250 GB/day
source/year    : 250 GB/day x 365              = 91 TB/year
derived/year   : 91 TB x 10%                    = about 9 TB/year
total/year     : 91 TB + 9 TB                   = about 100 TB before replicas/versioning

queue work     : 500,000 photos/day x 3 stages = 1.5M stage attempts/day
                1.5M / 86,400                   = 17.4 stage messages/s average
```

These are daily averages; short upload bursts can be much higher. Object storage
takes the large byte volume. PostgreSQL stores metadata and workflow state, not image
blobs. Queue age and worker throughput determine whether holiday processing meets A3.

## 3. ARCHITECTURE

```text
Mobile / web client
    │ 1 request upload authorization
    ▼
Node.js API ──────────────── PostgreSQL
    │ 2 presigned upload         │ upload + outbox rows
    ▼                            ▼
Object storage              Outbox relay ───────▶ Work queue
    ▲                                              │
    │ 3 upload directly                            ▼
Client                                      Node.js workers
                                                  │
                           ┌──────────────────────┼──────────────────────┐
                           ▼                      ▼                      ▼
                     Virus scanner          Image processor        Push provider
                     (stage 1)              (stage 2)              (stage 3)
                           │                      │                      │
                           └────────── status and derived objects ──────┘
```

Communication map:

```text
#  From -> To             Style   Protocol             Retry / idempotency
C1 Client -> API          sync    HTTPS JSON           client retry; upload_id
C2 Client -> object store sync    signed upload URL    retry same object key
C3 API -> PostgreSQL      sync    SQL transaction      upload_id unique
C4 Relay -> queue         async   outbox publish       event_id; retry until sent
C5 Worker -> object store sync    SDK                  retry; deterministic keys
C6 Worker -> PostgreSQL   sync    SQL transaction      photo_id + stage unique
C7 Worker -> push         async   HTTPS                notification key; retry
```

## 4. DATA MODEL AND API

```text
photos(
  id UUID PK, user_id, source_key UNIQUE, status, created_at,
  scan_status, strip_status, thumbnail_status, failure_code
)
derived_assets(photo_id, kind, object_key UNIQUE, checksum, created_at)
outbox(id UUID PK, aggregate_id, event_type, payload, created_at, sent_at)
processed_events(event_id UUID PK, processed_at)
```

Store only object keys and metadata in PostgreSQL. Enforce ownership on every read
and use `(photo_id, kind)` as a unique key for derived assets.

```text
POST /uploads
  auth: user token; rate and quota limits
  input: content type, byte size, optional checksum, idempotency key
  response: 201 {photo_id, upload_url, expires_at}

POST /uploads/{photo_id}/complete
  auth: owner; confirm object exists and size/type are acceptable
  response: 202 {photo_id, status:"queued"}

GET /photos/{photo_id}
  auth: owner; response includes processing state and safe asset URLs
```

The completion endpoint is idempotent. The API verifies the uploaded object before
marking it queued; never trust client-reported completion alone.

## 5. REQUEST FLOWS

Upload and enqueue:

```text
Client            API              PostgreSQL        Object store       Relay / queue
  │─ POST upload ─▶│                   │                   │                  │
  │                │─ create photo ───▶│                   │                  │
  │◀─ upload URL ──│                   │                   │                  │
  │──────────────────── PUT source object ────────────────▶│                  │
  │─ POST complete ▶│─ verify object ─────────────────────▶│                  │
  │                │─ status + outbox ─▶│                  │                  │
  │◀─ 202 queued ──│                   │                  │                  │
  │                │                   │◀─ read unsent ───│                  │
  │                │                   │                  │─ publish event ─▶│
```

Processing:

```text
Queue         Worker          Object store       PostgreSQL       Push provider
  │─ scan job ▶│                  │                  │                  │
  │            │─ fetch source ─▶│                  │                  │
  │            │─ scan / strip / thumbnail          │                  │
  │            │─ write derived ─▶│                  │                  │
  │            │─ stage status + next outbox ──────▶│                  │
  │◀─ ack after commit ──────────│                  │                  │
  │            │                  │                  │─ relay next job ▶│
  │            │                  │                  │                  │
  │            │─ final status + notification outbox ────────────────▶│
```

Use a state machine: `uploaded -> queued -> scanning -> transforming ->
complete | failed | quarantined`. A detected virus ends in `quarantined`; it must
never reach thumbnailing or user delivery. A permanent processing error becomes
`failed` with a retry action where appropriate.

## 6. DECISIONS

```text
D1  Object storage for image bytes
    Context   : F1, N1, about 100 TB/year including derived assets (A2, A4)
    Options   : (a) PostgreSQL large objects  (b) object storage plus metadata in PostgreSQL
    Chosen    : (b)
    Because   : 250 GB/day of source images (section 2) is a poor fit for database
                backups, replication, and ordinary metadata queries
    Gave up   : SQL transactions spanning image bytes and metadata
    Revisit if: retention or actual image sizes differ materially from A2 or A4

D2  Queue plus staged workers, not Kafka
    Context   : F2, N2, about 17.4 stage messages/s on the holiday day average (A1)
    Options   : (a) PostgreSQL polling queue  (b) managed work queue  (c) Kafka
    Chosen    : (b)
    Because   : a work queue handles independent jobs and retries; this scale has no
                stated replay or multi-consumer stream requirement
    Gave up   : a new managed dependency and eventual consistency between stages
    Revisit if: queue age or throughput misses A3, or multiple replaying consumers emerge

D3  Transactional outbox from PostgreSQL
    Context   : F1, N1; upload state and processing event must agree
    Options   : (a) publish after DB commit  (b) outbox row in the same transaction
    Chosen    : (b)
    Because   : a crash between commit and publish in (a) can strand an accepted photo
    Gave up   : relay code and outbox cleanup operations
    Revisit if: a durable queue transactionally integrated with the database is adopted

D4  At-least-once jobs with idempotent stages
    Context   : F2, N2; workers and providers can time out after doing work
    Options   : (a) at-most-once and accept missed work  (b) retry with deduplication
    Chosen    : (b)
    Because   : duplicate delivery is recoverable with unique stage records and
                deterministic object keys; lost processing is not acceptable (N1)
    Gave up   : dedupe state, retry policy, and occasional duplicate computation
    Revisit if: measured duplicate work becomes a material cost or latency problem

D5  Push only after durable completion
    Context   : F3, A5
    Options   : (a) push inline in final worker  (b) notification outbox and sender
    Chosen    : (b)
    Because   : push-provider downtime must not roll back completed photo processing
    Gave up   : notification can lag behind completion
    Revisit if: product needs a different notification freshness target
```

## 7. FAILURE MODES

```text
Component             Copies / protection       Failure effect             Response
API                   multiple instances         uploads cannot be signed    health checks, retry
PostgreSQL             managed HA + backups       state or outbox unavailable fail upload completion;
                                                                          restore and reconcile
Object storage         versioning / lifecycle     source unavailable          retry; verify durability
Queue                  durable managed queue      processing delayed          alert on oldest age;
                                                                          replay outbox
Worker                  multiple instances        backlog grows               scale on age and CPU;
                                                                          cap concurrency
Push provider           external dependency       notification delayed        retry; dead-letter;
                                                                          expose status in API
```

| Failure | Handling |
|---|---|
| Client repeats completion | Unique upload ID and idempotent response |
| Queue message repeats | `processed_events` and per-stage unique constraint |
| Worker dies mid-image | Visibility timeout expires; another worker retries |
| Poison or corrupt image | Bounded retries, then quarantine or DLQ with photo ID |
| Holiday backlog | Scale workers; reject new uploads only at explicit quota boundary |
| Push provider outage | Retry separately; keep photo complete and expose state via GET |
| Object uploaded, completion never called | Expire abandoned upload and clean object after grace period |

Residual risk: one region is assumed. Multi-region recovery adds cost and operational
work; choose explicit RPO/RTO before requiring it.

## 8. SECURITY AND ABUSE

```text
Use short-lived signed upload URLs, per-user quotas, size/type validation, and
server-side ownership checks. Scan in an isolated worker with no broad network access;
quarantine failures. Encrypt objects and database, restrict worker roles by bucket and
prefix, and never trust EXIF or file extensions as validation.
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Run the API and workers as managed containers or the team’s existing Node.js hosting.
Use managed PostgreSQL with backups, object storage with lifecycle rules, and a managed
queue. Keep one region and multiple zones initially. Verify provider quotas, durability,
and pricing with current vendor documentation. The main cost drivers are retained bytes,
image reads/writes, worker CPU, queue requests, and push delivery.

## 10. OPERATIONS

```text
SLIs : upload completion success; queue oldest-message age; processing duration;
       failed/quarantined rate; push delivery result
SLO : p95 completion under 15 min normally; under 24 h during holiday burst (A3)
Alerts: oldest queue age approaching target; DLQ growth; outbox relay stalled;
        storage errors; PostgreSQL pool saturation
Runbooks: replay outbox safely; redrive DLQ; reconcile objects and DB; purge abandoned uploads
```

Set worker concurrency from measured memory use per image and available CPU. Alert on
age as well as depth; a large queue can be healthy if it is draining quickly.

## 11. CODE SKELETON

```js
// API transaction: metadata and outbox commit together (D3)
async function completeUpload({ userId, photoId }) {
  const object = await storage.head(sourceKey(photoId));
  validateSizeAndType(object);

  return db.transaction(async (tx) => {
    const photo = await tx.photos.lockOwned(photoId, userId);
    if (photo.status !== "uploaded") return photo;

    await tx.photos.setStatus(photoId, "queued");
    await tx.outbox.insert({
      id: crypto.randomUUID(),
      aggregateId: photoId,
      eventType: "photo.scan.requested",
      payload: { photoId, sourceKey: photo.sourceKey, version: 1 },
    });
    return { photoId, status: "queued" };
  });
}

// Worker: ack only after stage result and next event are durable (D4)
async function handleScanRequested(event) {
  if (await db.processedEvents.exists(event.id)) return;

  const result = await scanner.scan(event.sourceKey);
  await db.transaction(async (tx) => {
    await tx.processedEvents.insertIfAbsent(event.id);
    if (result.infected) {
      await tx.photos.setStatus(event.photoId, "quarantined");
      return;
    }
    await tx.photos.setStatus(event.photoId, "scanning_complete");
    await tx.outbox.insert({
      id: crypto.randomUUID(),
      aggregateId: event.photoId,
      eventType: "photo.transform.requested",
      payload: { photoId: event.photoId, version: 1 },
    });
  });
  await queue.ack(event);
}
```

## 12. EVOLUTION

- First scale step: tune worker concurrency and autoscaling from queue age, while keeping
  the same data model and stage contracts.
- If holiday bursts exceed A1’s 24-hour shape, add upload admission quotas and measure
  peak minute rates; daily averages do not size network or worker concurrency.
- Add separate notification workers or provider adapters if push delivery becomes a
  meaningful source of delay.
- Revisit PostgreSQL partitioning only when measured metadata volume or query latency
  requires it; image bytes stay outside PostgreSQL.
