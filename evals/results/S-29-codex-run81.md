<!-- scenario: S-29 | agent: codex | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 94 | skill: 062b458
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 94.0, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:15:10Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Greenfield design. Depth: standard. Scale tier: growth, with holiday bursts. Platform: neutral; cloud mapping included.

- Direct uploads keep 2.5 TB/day of holiday traffic off the API fleet.
- A managed queue lets scanning and image work absorb bursts without dropping jobs.
- Keep the product as a Node.js modular monolith, with a separate worker process and PostgreSQL metadata.

Follows: modular monolith, asynchronous work queue, transactional outbox, idempotent
consumers, least privilege, and object storage for binary files.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type    Requirement                              Target or measure
F1  func    Upload and back up photos                Complete upload is durable before ack
F2  func    Scan, strip EXIF, make thumbnails         Publish ready state when all pass
F3  func    Push a completion notification            Best effort; retry delivery
N1  scale   Handle normal and holiday load            50k/day; 10x burst
N2  latency Processing completion                     p95 < 10 min at normal load
N3  durab   No acknowledged photo loss                Object durability + DB recovery plan
N4  ops     Team has three engineers                  Avoid a large service fleet
```

Non-goals: album sharing, face recognition, cross-region active-active, and real-time
photo editing.

Assumptions:

- A1: 10x burst means 500,000 photos/day, sustained for a holiday day.
- A2: Each upload is one photo, 5 MB average; clients can retry with an idempotency key.
- A3: Processing is complete when the sanitized original and thumbnails are stored and
  the malware scan passes.
- A4: Keep both the sanitized original and thumbnails; delete the quarantined upload
  after processing. Retention and legal deletion policy are product decisions.
- A5: One region with multiple availability zones is sufficient at launch.
- A6: Push provider delivery is outside the service's control; notification delivery is
  retried and recorded, but cannot be guaranteed.

## 2. NAPKIN MATH

```text
Normal ingest   : 50,000 photos/day / 86,400 s = 0.58 photos/s average
Holiday ingest  : 500,000 photos/day / 86,400 s = 5.8 photos/s average
Peak planning   : assume 10x holiday hourly burst = 58 photos/s (A1)
Normal bytes    : 50,000 x 5 MB = 250 GB/day
Holiday bytes   : 500,000 x 5 MB = 2.5 TB/day
Normal yearly   : 250 GB/day x 365 = 91.25 TB/year of source uploads
Holiday transfer: 2.5 TB / 86,400 s = about 29 MB/s average
Burst transfer  : 58 photos/s x 5 MB = 290 MB/s into object storage
```

This is not a database-throughput problem. It is an object-storage bandwidth and
background-processing problem. Use direct-to-object-store uploads and scale workers from
queue depth. If each photo yields 3 MB of thumbnails on average (assumption A7),
holiday output adds up to `500,000 x 3 MB = 1.5 TB/day`; measure actual output before
setting storage budgets.

## 3. ARCHITECTURE

```text
 Client
   │ 1 create upload (sync)
   ▼
 API (Node.js modular monolith) ──2 metadata + outbox (sync)──▶ PostgreSQL
   │                                                           │
   │ 3 short-lived upload URL (sync)                           │ 4 publish event
   ▼                                                           ▼
 Object storage ◀──5 photo bytes (direct)── Client           Queue
   │                                                           │
   │ 6 object-created event (async)                            │ 7 work event
   └──────────────────▶ API / reconciler                       ▼
                                                    Worker fleet (Node.js)
                                                    scan → strip EXIF
                                                    → make thumbnails
                                                           │
                                      8 output objects + state update
                                                           ▼
                                                Object storage + PostgreSQL
                                                           │
                                                           │ 9 ready event
                                                           ▼
                                              Notification worker → Push provider
```

Communication map:

```text
Client → API: HTTPS control calls and short-lived upload credentials
Client → object storage: photo bytes, direct upload
API → PostgreSQL: synchronous metadata, idempotency, and outbox transaction
Outbox relay → queue: asynchronous, at-least-once event publication
Queue → workers: asynchronous processing jobs
Workers → object storage: read quarantine object and write processed variants
Workers → PostgreSQL: conditional state transitions and notification outbox
Notification worker → push provider: asynchronous delivery attempt
```

## 4. DATA MODEL AND API

```text
photos
  id UUID PK, owner_id, client_upload_key, state, quarantine_key,
  clean_key, metadata_json, created_at, ready_at, failure_code
  UNIQUE(owner_id, client_upload_key)
  Index: (owner_id, created_at DESC)

photo_variants
  photo_id FK, kind, object_key, width, height, bytes
  PK(photo_id, kind)

outbox
  id UUID PK, aggregate_id, event_type, payload, created_at, published_at
  Index: (published_at, created_at)

notification_deliveries
  id UUID PK, photo_id, user_id, provider, state, attempt_count,
  next_attempt_at, provider_message_id
  UNIQUE(photo_id, user_id, provider)
```

Access patterns: list a user's photos by newest first; retrieve one photo by ID;
find pending photos for reconciliation. Photo bytes never go in PostgreSQL.

```text
POST /v1/photos
  { clientUploadKey, contentType, bytes }
  → 201 { photoId, uploadUrl, expiresAt }
  Idempotency: owner_id + clientUploadKey

POST /v1/photos/{id}/complete
  → 202 { photoId, state: "uploaded" }
  API verifies object existence and size before accepting completion.
  Duplicate completion returns current state.

GET /v1/photos/{id}
  → 200 { state, variants } | 404
  Variants are short-lived signed URLs after ready state.

Event: PhotoUploaded { eventId, photoId, objectKey, checksum }
Event: PhotoReady { eventId, photoId }
Event: PhotoProcessingFailed { eventId, photoId, reasonCode }
```

States: `created → uploaded → processing → ready`; failures go to `retrying` or
`failed`. A malware-positive photo goes to `rejected`; it is never exposed through
read APIs. State updates use conditional writes so duplicate jobs cannot move a photo
backwards.

## 5. REQUEST FLOWS

Upload and enqueue:

```text
Client             API             PostgreSQL          Object storage
  │ POST /photos     │                   │                    │
  ├─────────────────▶│ insert photo +    │                    │
  │                  │ outbox in tx      ├───────────────────▶│
  │                  │◀──────────────────┤                    │
  │◀─ signed URL ────┤                   │                    │
  │ PUT bytes ────────────────────────────────────────────────▶│
  │ POST complete    │                   │                    │
  ├─────────────────▶│ HEAD object       ├───────────────────▶│
  │                  │ mark uploaded +   │                    │
  │                  │ outbox in tx      ├───────────────────▶│
  │◀─ 202 ───────────┤                   │                    │
```

Processing and notification:

```text
Outbox relay       Queue          Worker       Storage       PostgreSQL
     │ publish event │              │             │              │
     ├──────────────▶│              │             │              │
     │               ├─ deliver ───▶│             │              │
     │               │              ├─ read ─────▶│              │
     │               │              │ scan, strip, resize        │
     │               │              ├─ write ────▶│              │
     │               │              ├─ ready + notification outbox ─▶│
     │               │◀─ ack ───────┤             │              │
     │               │              │             │              │
Notification relay publishes ready event; notification worker retries the push call.
```

## 6. DECISIONS

```text
D1  Direct upload to object storage
    Context   : 290 MB/s possible during assumed burst (A1)
    Options   : (a) stream through API  (b) short-lived signed upload URL
    Chosen    : (b)
    Because   : the API avoids carrying the 5 MB/photo payload and its burst bandwidth
    Gave up   : immediate API control over bytes; completion must verify the stored object
    Revisit if: clients cannot upload directly or storage policy requires proxy inspection

D2  Queue-backed workers with a modular monolith
    Context   : scanning and image work are asynchronous (F2, N2); team has 3 engineers
    Options   : (a) synchronous API processing  (b) modular monolith plus worker processes
                (c) independent service per processing step
    Chosen    : (b)
    Because   : the 58 photos/s burst can be buffered and worker concurrency scaled separately
    Gave up   : independent deployments per step; queue, worker, and event contracts need ops
    Revisit if: teams or workload need different release cadence or isolated scaling

D3  PostgreSQL metadata and transactional outbox
    Context   : metadata changes and job publication must not diverge
    Options   : (a) commit DB then publish  (b) transactional outbox plus relay
    Chosen    : (b)
    Because   : the outbox row commits with the photo state in one PostgreSQL transaction
    Gave up   : relay polling and duplicate deliveries; consumers must be idempotent
    Revisit if: outbox lag or write load becomes a measured PostgreSQL bottleneck

D4  Quarantine, scan, then publish sanitized variants
    Context   : untrusted image bytes need malware scan and EXIF removal (F2)
    Options   : (a) expose immediately and clean later  (b) quarantine until all checks pass
    Chosen    : (b)
    Because   : an upload is not downloadable until scan and transformation succeed (A3)
    Gave up   : users wait for processing; quarantine needs lifecycle cleanup
    Revisit if: product requires immediate preview, then add an explicitly isolated preview
                path with no original download
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies / zones       Failover                 SPOF?  Fix or accepted risk
API                 2+ / 2+              health check             no     stateless replicas
PostgreSQL          managed HA / 2+      automatic failover        no     PITR and restore drill
Object storage      managed / regional   provider redundancy       no     verify chosen service
Queue               managed / regional   provider recovery         no     retain and redrive jobs
Workers             2+ / 2+              queue redelivery          no     idempotent processing
Push provider       external             retry / alternate route   yes    best effort (A6)
Region              1                    restore in second region  yes    accepted at launch (A5)
```

```text
# Component       Failure                 Effect                  Detect          Mitigate
1 Object storage  slow or unavailable     uploads stall            upload errors   retry, resumable upload
2 PostgreSQL      unavailable             no new upload sessions   DB health       managed failover, PITR
3 Queue           unavailable             jobs wait in outbox      outbox age      relay retries, alert
4 Worker          crash or timeout        photo remains pending    job age         retry, dead-letter queue
5 Scanner         down or false positive  delay or rejection       scan metrics    quarantine, manual review
6 Push provider   slow or rejects         notification delayed     delivery rate   backoff, token cleanup
7 Worker bug      corrupt output          bad thumbnails           output checks   versioned keys, replay
```

Residual risk: a regional outage interrupts service; recovery depends on restoring the
database and object data in a second region (A5).

Edge cases:

```text
E1 Duplicate upload complete or queue delivery → unique upload key and idempotent worker
E2 Worker dies after writing files → deterministic versioned keys; retry overwrites safely
E3 Client abandons upload → expire incomplete sessions and quarantine objects
E4 Poison file or repeated crash → retry limit, dead-letter queue, reject without publish
E5 User deletes during processing → conditional state check before ready; cleanup all variants
E6 Push token invalid → mark token inactive; do not retry permanent provider errors
```

## 8. SECURITY AND ABUSE

Use private buckets, short-lived per-object upload URLs, owner-scoped authorization,
content sniffing and size limits, malware quarantine, encrypted transport/storage, and
least-privilege worker roles. Do not trust filename or client MIME type. Avoid logging
signed URLs, EXIF values, or photo contents.

## 9. DEPLOYMENT AND CLOUD MAPPING

Run API and workers as managed containers in two or more zones; use one region initially.
Keep PostgreSQL private; permit object storage access only through scoped roles. Verify
queue retention, message limits, storage quotas, service SLAs, and scan licensing against
current provider documentation before launch.

```text
Role              AWS                   Azure                 Google Cloud
API / workers     ECS / Fargate         Container Apps        Cloud Run
PostgreSQL        RDS for PostgreSQL    Azure Database for    Cloud SQL for
                                        PostgreSQL            PostgreSQL
Object storage    S3                    Blob Storage          Cloud Storage
Queue             SQS                   Service Bus           Pub/Sub
Secrets           Secrets Manager       Key Vault             Secret Manager
```

Cost drivers: 91.25 TB/year of source data at normal load, output variants (A7),
retention, object reads/writes, queue operations, worker CPU/memory for scanning and
image transforms, database size, and push-provider charges. Verify exact prices and
egress charges with the selected provider calculator.

```text
Data class        Store          Backup / copies                 RPO      RTO   Tested
Photo objects     Object store   versioning; separate account     minutes  hours restore drill
Metadata/outbox   PostgreSQL     PITR + encrypted cross-account   minutes  1 h   restore drill
Queue             Managed queue  rebuild from outbox / DB         n/a      hours redrive drill
Secrets/config    Secret store   protected backup + IaC           0        2 h   rebuild drill
```

## 10. OPERATIONS

```text
SLI/SLO: upload session success ≥ 99.9% monthly; processing completion p95 < 10 min
         at normal load (N2); notification attempts recorded and retried (A6).
Alerts : oldest outbox row > 1 min; oldest queue job > 5 min; processing failures > 1%;
         storage error rate > 1%; PostgreSQL saturation or replication lag.
Metrics: upload bytes, queue depth and age, per-stage duration, retries, dead letters,
         rejected files, output bytes/photo, push outcomes.
Rollout: deploy schema additively; deploy consumers before producers; canary workers;
         retain old readers until queued event versions drain.
Runbook: pause worker intake, keep accepting safe uploads, restore capacity, replay
         dead-letter jobs, verify object/state reconciliation, then resume notifications.
```

## 11. CODE SKELETON

```text
src/
  api/photos.ts
  domain/photo-state.ts
  ports/photo-repository.ts
  adapters/postgres-photo-repository.ts
  adapters/object-store.ts
  workers/process-photo.ts
  workers/send-notification.ts
  jobs/outbox-relay.ts
```

```ts
interface PhotoRepository {
  createAndEnqueue(input: CreatePhoto): Promise<Photo>;
  markUploaded(id: string, objectKey: string): Promise<boolean>;
  claimProcessing(id: string): Promise<boolean>;
  markReady(id: string, variants: Variant[]): Promise<boolean>;
}

async function completeUpload(req: Request, user: User) {
  const photo = await photos.getOwned(req.params.id, user.id);
  if (!photo) throw notFound();
  const head = await objectStore.head(photo.quarantineKey, { timeoutMs: 2000 });
  if (!head || head.bytes > MAX_PHOTO_BYTES) throw invalidUpload();

  // One DB transaction: state update and outbox event (D3).
  await db.transaction(async tx => {
    const changed = await tx.photos.markUploadedIfCreated(photo.id);
    if (changed) await tx.outbox.insert({
      type: "PhotoUploaded", aggregateId: photo.id
    });
  });
  return accepted({ photoId: photo.id, state: "uploaded" });
}

async function processPhoto(job: PhotoUploaded) {
  if (!await photos.claimProcessing(job.photoId)) return; // duplicate delivery (D3)
  const source = await objectStore.read(job.objectKey, { timeoutMs: 30_000 });
  const result = await pipeline.withTimeout(120_000, async () => {
    await scanner.assertClean(source);                    // quarantine (D4)
    const clean = await image.stripExif(source);
    return image.makeVariants(clean);
  });
  const variants = await objectStore.writeVersioned(result); // retry safe (D4)
  await photos.markReadyAndEnqueueNotification(job.photoId, variants);
  // Ack queue message only after durable output and DB state commit.
}
```

Omitted: auth middleware, schema migration, bounded retry/backoff, dead-letter handling,
and provider adapters. `markReadyAndEnqueueNotification` must atomically update photo
state and insert the notification outbox record.

## 12. EVOLUTION

At 10x beyond the holiday day, `5,000,000 / 86,400 = 58 photos/s` average; plan for
about 580 photos/s under the same 10x hourly burst assumption. First measure scanner and
transform throughput per worker, then add workers or queue partitions. If PostgreSQL
outbox polling is the bottleneck, move publication to logical decoding or a dedicated
event relay. Add a second region only when the availability or recovery target requires
the cost and operational burden. Revisit A7 and retention first, because object storage
dominates long-term growth.
