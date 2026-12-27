<!-- scenario: S-29 | agent: codex | variant: skill | run: 32
     date: 2026-12-26 | exit: 0 | seconds: 107 | skill: 6cb5adf
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 32, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 106.7, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:39:30Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
Mode: Greenfield design. Depth: standard. Scale tier: moderate storage volume with short,
predictable bursts.

Summary:
- Upload photo bytes directly to private object storage; keep PostgreSQL for ownership,
  processing state, and durable event publication.
- Run a Node.js API and separate Node.js workers from the same codebase. A managed queue
  absorbs bursts and distributes scan, EXIF, thumbnail, and notification jobs.
- Use at-least-once delivery with idempotent stage updates; a photo is ready only after
  required processing finishes.

Follows: C4 container view, modular monolith with ports and adapters, valet-key uploads,
transactional outbox, queue-based load leveling, idempotent consumers, OpenTelemetry, SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                  Target or measure
 F1  func   upload a photo and track its processing      status visible to owner
 F2  func   scan, strip EXIF, create thumbnails           all complete before ready
 F3  func   notify owner when processing finishes         push sent after ready
 N1  scale  absorb holiday upload burst                   10x daily volume
 N2  durab  retain accepted photo and metadata             no loss after acceptance
 N3  rel    API and status remain available                99.9% monthly (A4)
 N4  oper   small team can run the system                   3 engineers; existing Node.js,
                                                           PostgreSQL
 A1        50,000 photos/day, 5 MB average; holidays are 10x
 A2        retain photos for 5 years; thumbnails total 0.5 MB/photo
 A3        accepted means upload verified and metadata committed
 A4        one region, three availability zones; 99.9% API target
 A5        upload clients can retry and resume failed uploads
```

Non-goals: shared albums, search or face recognition, multi-region active-active,
instant processing guarantees, and keeping both raw and sanitized copies indefinitely.
The design assumes the accepted backup is the sanitized photo; confirm that product meaning
before launch.

## 2. NAPKIN MATH

```text
 Average uploads : 50,000 / 86,400 = 0.58 photos/s
 Holiday uploads : 500,000 / 86,400 = 5.8 photos/s
                 -> queue and worker concurrency should handle at least 10x average.

 Inbound bytes   : 50,000 x 5 MB = 250 GB/day
 Holiday bytes   : 500,000 x 5 MB = 2.5 TB/day
                 -> clients must upload directly to object storage; API proxying would
                    make the API carry 2.5 TB/day during the burst.

 Original storage: 50,000 x 5 MB x 365 = 91.25 TB/year
 5-year originals: 91.25 TB x 5 = 456 TB before replicas and provider overhead
 Thumbnails      : 50,000 x 0.5 MB x 365 x 5 = 45.6 TB over 5 years
                 -> originals dominate; lifecycle, retention, and deletion policies matter.

 Scan read rate  : 2.5 TB / 86,400 = 29 MB/s during a holiday-day average
                 -> scanning 5 MB originals adds about 29 MB/s read traffic on average;
                    size scan capacity for a more concentrated burst too.
```

The 10x factor describes daily volume, not an instantaneous rate. A1 does not say how
uploads cluster within a holiday day. Plan worker and storage limits for 10x daily volume,
then measure peak 1-minute and 15-minute rates to tune concurrency and quotas.

## 3. ARCHITECTURE

```text
 Mobile / web client
   │ 1 create upload session; 4 read photo status
   │ 2 PUT photo bytes to signed URL
   ▼
 ┌──────────────────────────────────────┐
 │ Node.js API (stateless, 3 zones)     │─── 1,4 ───▶ PostgreSQL
 └───────────────────┬──────────────────┘               │
                     │ 2 signed upload URL              │ 3 transactional outbox
                     ▼                                   ▼
             ┌─────────────────┐                 ┌──────────────┐
             │ Private object  │                 │ Outbox relay │
             │ storage         │                 └──────┬───────┘
             └────────┬────────┘                        │ 3
                      │ 5 upload confirmed              ▼
                      │                        ┌──────────────────┐
                      └───────────────────────▶│ Managed queue    │
                                               └────────┬─────────┘
                                                        │ 6
                                                        ▼
                                    ┌────────────────────────────────┐
                                    │ Node.js processing workers     │
                                    │ scan → strip EXIF → thumbnails │
                                    └───────────┬────────────┬───────┘
                                                │ 7          │ 8
                                                ▼            ▼
                                          Object storage  PostgreSQL
                                                             │ 9
                                                             ▼
                                                    Push notification
```

Communication map:

```text
#  From -> To                 Style       Protocol              Failure handling
C1  Client -> API             sync        HTTPS JSON            retry with same key
C2  Client -> object storage  sync        signed HTTPS PUT      resume/retry upload
C3  API -> PostgreSQL         sync        pooled SQL            timeout; return 503
C4  PostgreSQL -> relay       local       outbox polling         retry until published
C5  Relay -> queue            async       queue SDK              retry; outbox stays pending
C6  Queue -> workers          async       competing consumers    visibility timeout, DLQ
C7  Workers -> object storage sync        private object API     retry stage idempotently
C8  Workers -> PostgreSQL     sync        pooled SQL             transaction; retry
C9  Worker -> push provider   async       provider HTTPS API      retry, then DLQ
```

## 4. DATA MODEL AND API

Access patterns: owner lists photos by recent upload; workers fetch one photo’s current
stage and object keys; clients fetch one photo’s status. Keep PostgreSQL metadata small;
store photo bytes and thumbnails in object storage.

```text
photos(
  id UUID PK, owner_id, upload_key UNIQUE, original_key,
  sanitized_key, status, size_bytes, checksum, created_at,
  completed_at, failure_code, version
)
photo_derivatives(photo_id, kind, object_key, checksum, UNIQUE(photo_id, kind))
outbox(id UUID PK, aggregate_id, event_type, payload, created_at, published_at)
processed_events(event_id UUID PK, consumer, processed_at)
```

`photos` status: `upload_pending → uploaded → processing → ready | failed`.
Stage completion and its next outbox event are committed together. Enforce owner access in
every query; use `(owner_id, created_at DESC, id)` for cursor-based listing.

```text
POST /v1/uploads
  Auth: user token; body includes size, declared type, checksum, idempotency key
  Returns: 201 {photo_id, upload_url, expires_at}
  Effect: transaction inserts pending photo and idempotency result

POST /v1/photos/{id}/complete
  Auth: owner; verify object exists, size and checksum; transaction marks uploaded and
        writes photo.uploaded to outbox; repeated request returns current status

GET /v1/photos/{id}
  Auth: owner; returns status and derivative availability

GET /v1/photos?cursor=...
  Auth: owner; bounded cursor page, newest first

Errors: RFC 9457 problem details; 401/403, 404, 409, 413, 429 with Retry-After, 503.
```

Use short-lived, single-object upload URLs with size limits. The client never chooses the final
object key. Keep raw upload objects private and temporary; delete them after successful
sanitization or after an abandoned-upload retention window.

## 5. REQUEST FLOWS

Upload and accept:

```text
Client            API             PostgreSQL       Object storage
  │ POST /uploads   │                  │                   │
  │────────────────▶│ insert pending   │                   │
  │                 │─────────────────▶│                   │
  │                 │ signed URL       │                   │
  │◀────────────────│                  │                   │
  │ PUT bytes to signed URL                                │
  │───────────────────────────────────────────────────────▶│
  │ POST /complete  │ HEAD/check object                     │
  │────────────────▶│──────────────────────────────────────▶│
  │                 │ BEGIN; status=uploaded; outbox event  │
  │                 │─────────────────▶│                   │
  │ 202 processing  │                  │                   │
  │◀────────────────│                  │                   │
```

Processing and notification:

```text
Outbox relay       Queue          Worker          PostgreSQL      Storage / Push
     │ publish event │               │                 │                 │
     │──────────────▶│ deliver       │                 │                 │
     │               │──────────────▶│ claim stage     │                 │
     │               │               │────────────────▶│                 │
     │               │               │ scan, strip EXIF, create thumbs  │
     │               │               │─────────────────────────────────▶│
     │               │               │ update stage + outbox in txn     │
     │               │               │────────────────▶│                 │
     │               │ ack message   │                 │                 │
     │               │◀──────────────│                 │                 │
     │               │     when all required stages ready, enqueue push │
     │               │──────────────▶│ push provider call ─────────────▶│
```

If push delivery fails, the photo remains `ready`; retry notification separately and let the
client recover by reading status. A push is a hint, not the source of truth.

## 6. DECISIONS

```text
D1  Modular monolith with separate worker processes
    Context   : one team of 3 and one existing Node.js/PostgreSQL stack (N4)
    Options   : (a) microservices per processing stage  (b) shared modules, API and workers
    Chosen    : (b)
    Because   : N4 gives one small team; separate deployable services add on-call and
                network failure work without a team boundary.
    Gave up   : independent release and scaling per stage; workers still scale separately.
    Revisit if: stage teams or distinct release cadences emerge -> split that stage.

D2  Direct-to-object-storage uploads
    Context   : holiday volume is 2.5 TB/day (N1, section 2)
    Options   : (a) stream bytes through API  (b) signed direct upload
    Chosen    : (b)
    Because   : it removes 2.5 TB/day of holiday ingress from the Node.js API fleet.
    Gave up   : API cannot inspect bytes before upload; completion verifies object metadata
                and workers validate actual content before accepting it.
    Revisit if: clients cannot use signed uploads -> add a resumable upload gateway.

D3  Managed queue plus PostgreSQL transactional outbox
    Context   : processing is asynchronous and holiday uploads are 10x (N1)
    Options   : (a) poll PostgreSQL as the job queue  (b) managed queue + outbox
    Chosen    : (b)
    Because   : a queue absorbs the burst; the outbox prevents a committed upload event from
                being lost between PostgreSQL and the queue.
    Gave up   : a broker dependency and duplicate deliveries; workers deduplicate by event ID.
    Revisit if: replayable multi-consumer history becomes required -> evaluate a durable log.

D4  At-least-once processing; PostgreSQL stage state is authoritative
    Context   : workers and providers can time out after doing work (F2, F3)
    Options   : (a) exactly-once claim across all systems  (b) at-least-once plus idempotency
    Chosen    : (b)
    Because   : object storage, PostgreSQL, and push cannot share one atomic transaction.
    Gave up   : possible duplicate work; deterministic object keys and unique stage rows
                make retries safe.
    Revisit if: measured duplicate work exceeds the cost of a stronger workflow service.
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies / zones       Failover              Tested        SPOF?  Handling
API                3 / 3                health checks         instance kill no     replace
PostgreSQL         primary + standby    managed promotion     drill gate    no     reconnect
Object storage     provider managed     provider managed      restore gate  no     versioning
Queue              provider managed     provider managed      outage drill  no     outbox retry
Workers            2+ / 3               autoscale             kill test     no     redelivery
Push provider      1 provider           none                  outage drill  yes    delayed push
Region             1                    restore elsewhere     restore gate  yes    accepted A4
```

```text
Failure             Effect                        Detection              Response
Queue unavailable   processing waits              outbox age             retain rows; retry relay
Worker crash        message redelivered           visibility expiry      idempotent stage retry
Poison image        photo cannot finish           retry count / DLQ      quarantine; mark failed
DB unavailable      API cannot accept completion   DB health / 503        fail over; client retries
Push outage         ready photo, no push           push DLQ / age         retry; status remains true
Bad upload          resource abuse or parser risk  validation / scan      size/type limits; isolate
```

Bound queue age and retries. After a small capped retry count, dead-letter the event and
surface a recoverable failure for operator replay. Do not retry a permanently invalid image.

## 8. SECURITY AND ABUSE

```text
Threat                    Control
Cross-user photo access   owner check on every API and object-key operation
Malware / parser exploit  scan first; sandboxed worker; patched image libraries
Upload abuse              auth, per-user quotas, size caps, rate limits, 429
Metadata privacy          strip EXIF before durable sanitized object is exposed
Object disclosure         private buckets, short-lived signed URLs, encryption in transit
Credential compromise    workload identity, least privilege, secret manager, audit logs
```

Limit worker CPU, memory, image dimensions, and decompression ratio. Never trust declared
MIME type; inspect file signatures. Avoid logging EXIF, signed URLs, or image contents.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run API and workers as managed containers in three zones; use managed PostgreSQL, private
object storage, and a managed queue. This matches a small team better than operating a
Kubernetes cluster. Keep API and worker identities separate and restrict each to its needed
tables, queues, and object prefixes.

```text
Role             AWS                         Azure                   Google Cloud
Containers       ECS/Fargate                 Container Apps          Cloud Run
PostgreSQL       RDS for PostgreSQL           Azure Database for PG   Cloud SQL for PostgreSQL
Object storage   S3                           Blob Storage            Cloud Storage
Queue            SQS                          Service Bus             Pub/Sub
Secrets          Secrets Manager              Key Vault               Secret Manager
```

Data protection plan; verify provider settings and published recovery behavior before launch:

```text
Data class       Store               Backup / copy                 RPO       RTO    Test
Photo objects    private object store versioning + separate account  minutes   4 h    restore sample
Metadata/events  managed PostgreSQL   PITR + immutable export        5 min     1 h    restore drill
Config           version control      remote + infrastructure code   0         2 h    rebuild
```

Largest cost drivers are retained object storage, processing CPU, scanning reads, and photo
delivery egress. Use lifecycle tiers only after checking retrieval fees and access patterns;
provide cost alerts by account and environment.

## 10. OPERATIONS

```text
SLI/SLO : upload-session and status API success >= 99.9% monthly; status p95 < 300 ms.
Freshness: 95% of photos ready within 15 minutes at normal load; holiday target set after
           measuring 1-minute arrival peaks and worker throughput.
Watch   : queue oldest-message age, outbox age, stage duration, DLQ count, DB pool saturation,
          object storage errors, scan failures, push failures, upload bytes by tenant.
Alerts  : page on API SLO burn, DB failover, or queue age exceeding the processing objective;
          ticket on rising DLQ and storage growth.
Rollout : canary API and workers; use backward-compatible event schemas and expand/contract DB
          migrations. Trace photo_id and event_id, never owner PII, across stages.
Runbooks: DB failover, queue backlog, DLQ replay, object restore, push provider outage.
```

## 11. CODE SKELETON

```ts
// Ports and domain stay independent of Node framework and cloud SDKs.
type PhotoUploaded = {
  id: string;
  photoId: string;
  ownerId: string;
  originalKey: string;
  checksum: string;
};

interface PhotoRepository {
  getForOwner(photoId: string, ownerId: string): Promise<Photo | null>;
  commitStageAndOutbox(update: StageUpdate, event?: DomainEvent): Promise<void>;
}

interface ObjectStore {
  inspect(key: string): Promise<{ size: number; checksum: string }>;
  sanitizeAndWrite(inputKey: string, outputKey: string): Promise<void>;
}

interface Queue {
  publish(event: DomainEvent): Promise<void>;
  ack(messageId: string): Promise<void>;
}

// Outbox relay: publish first, mark sent after; duplicates are expected and safe.
async function relay(row: OutboxRow): Promise<void> {
  await queue.publish(row.event);
  await outbox.markPublished(row.id);
}

// Consumer: dedupe and transition using a transaction; deterministic keys make retries safe.
async function processPhoto(event: PhotoUploaded): Promise<void> {
  const photo = await photos.get(event.photoId);
  if (await processedEvents.exists(event.id)) return;

  await scanner.scan(event.originalKey);
  await objects.sanitizeAndWrite(event.originalKey, photo.sanitizedKey);
  await thumbnails.create(photo.sanitizedKey, photo.id);

  await photos.commitStageAndOutbox(
    { photoId: photo.id, expectedVersion: photo.version, status: "ready" },
    { type: "photo.ready", photoId: photo.id, ownerId: photo.ownerId }
  );
}
```

`commitStageAndOutbox` must atomically record the processed event, stage update, and
`photo.ready` outbox row. Push delivery is a separate idempotent handler, so provider timeouts
cannot roll back a ready photo.

## 12. EVOLUTION

- If measured short-window peaks exceed worker capacity, autoscale consumers on oldest-message
  age and cap per-user upload concurrency.
- At 10x sustained daily volume, capacity becomes 500,000 photos/day and 2.5 TB/day inbound;
  object storage growth becomes about 912.5 TB/year for originals. Revisit retention, lifecycle
  policy, and processing cost before introducing Kafka or splitting services.
- If notification delivery guarantees become contractual, add provider delivery receipts and
  a notification status resource; push alone cannot prove user receipt.
- Open questions: are originals retained, or is the stripped image the only backup? What is the
  actual holiday upload time profile? What retention and deletion promises apply to originals,
  thumbnails, and backups?
