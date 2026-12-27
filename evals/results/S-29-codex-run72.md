<!-- scenario: S-29 | agent: codex | variant: skill | run: 72
     date: 2026-12-26 | exit: 0 | seconds: 105 | skill: 6cb5adf+dirty
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 72, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 104.6, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:58:08Z", "variant": "skill"} -->

Mode: greenfield design. Depth: standard. Scale tier: about 50,000 photos/day, with a 10x holiday burst. Platform: cloud-neutral; map to your current provider’s object storage and managed queue.

SUMMARY
- Uploads go straight to private object storage; PostgreSQL tracks ownership and processing state.
- A durable queue fans work out to retryable workers for scanning, EXIF stripping, and thumbnails.
- Completion is recorded once, then a separate notification worker sends the push.

Follows: modular monolith for API and domain logic, managed work queue, transactional outbox,
at-least-once delivery with idempotent handlers, object storage for media.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                  Target or measure
 F1  func   upload and list a user's photos               50,000 photos/day
 F2  func   scan, strip EXIF, and make thumbnails          all accepted photos
 F3  func   push when processing finishes                  sent after terminal state is stored
 N1  durab  accepted uploads survive service restarts      object + DB state durable
 N2  scale  holiday burst                                  10x daily volume
 N3  team   team and stack                                  3 engineers; Node.js + PostgreSQL
 N4  ops    recover from worker and provider failures       retries, DLQ, replay tooling
```

Non-goals: photo sharing, collaborative albums, real-time editing, and multi-region active-active.

Assumptions:

- A1: Each photo averages 5 MB; uploads are evenly spread across a day except for the 10x
  holiday burst.
- A2: The 10x burst lasts a full day. Shorter bursts need the same daily capacity but more
  temporary queue depth.
- A3: Keep original photos and processed derivatives for one year. Retention is a product
  decision and changes storage growth directly.
- A4: Allow up to 2 GB per photo; validate actual image format and dimensions. Reject larger
  files or route them through a separately capacity-limited path.
- A5: Processing can take minutes; users can see `processing` status and receive a push after
  completion. Push delivery itself is best effort through APNs/FCM.
- A6: One cloud region with multiple availability zones; no strict region-level disaster
  recovery target was supplied.

## 2. NAPKIN MATH

```text
 daily photos       : 50,000
 average rate       : 50,000 / 86,400 s = 0.58 photos/s
 holiday rate       : 500,000 / 86,400 s = 5.8 photos/s
 ingress average    : 50,000 x 5 MB = 250 GB/day
 ingress holiday    : 500,000 x 5 MB = 2.5 TB/day
 peak ingress rate  : 2.5 TB / 86,400 s = about 29 MB/s average over burst day
 original storage   : 250 GB/day x 365 = about 91 TB/year
 derivatives        : assume 3 thumbnails totaling 0.5 MB/photo;
                      50,000 x 0.5 MB = 25 GB/day, about 9 TB/year
 holiday queue      : 500,000 photos x 4 stage messages = 2M messages/day
                      2M / 86,400 s = about 23 messages/s average over burst day
```

The queue is not the hard part at this scale. Image CPU, temporary disk, object storage
throughput, and downstream push-provider limits need load tests. Direct-to-object-store uploads
keep the 5 MB average payload off the Node.js API fleet.

## 3. ARCHITECTURE

```text
 Client
    │ 1 request upload URL (sync)
    ▼
┌ Upload API (Node.js) ─────────
│ auth, quota, photo row
└──────┬────────────┬───────────
       │ 2 SQL      │ 3 signed upload
       ▼            ▼
┌ PostgreSQL ───┐  ┌ Private object storage ────────┐
│ photos, outbox│  │ originals and derived variants │
└──────┬────────┘  └──────────────┬─────────────────┘
       │ 4 outbox relay           │ 5 upload-complete event
       ▼                          │
┌ Managed work queue ◀────────────┘
│ scan -> strip -> thumbnails -> notify
└──────┬────────────┬────────────┘
       │ 6 job      │ 7 push request (async)
       ▼            ▼
┌ Node.js workers ┐ ┌ APNs / FCM ─────┐
│ bounded CPU pool│ │ device delivery │
└──────┬──────────┘ └─────────────────┘
       │ 8 status + outbox
       └──────────────▶ PostgreSQL
```

Arrows 1–3 are the upload path; processing and notification happen asynchronously. The upload
completion event is created only after the object exists and its size/checksum are verified.
Workers read and write private object keys; clients receive short-lived signed download URLs
after authorization.

Communication map:

```text
#   From -> To                 Style   Protocol        Retry / idempotency
C1  Client -> Upload API       sync    HTTPS JSON      client retry; Idempotency-Key
C2  Upload API -> PostgreSQL   sync    SQL             transaction; unique photo id
C3  Client -> Object storage   sync    signed HTTPS    client retry; object key + checksum
C4  Outbox relay -> Queue      async   queue API       retry; event_id
C5  Worker -> Object storage   sync    HTTPS           bounded retry; stage + photo version
C6  Worker -> PostgreSQL       sync    SQL             conditional stage transition
C7  Notify worker -> APNs/FCM  async   HTTPS           bounded retry; notification key
```

## 4. DATA MODEL AND API

Access patterns: authorize and list photos by owner and creation time; look up one photo by
`photo_id`; find pending outbox rows; deduplicate stage events; find device tokens by user.

```text
photos(
  photo_id UUID PK, owner_id UUID, status, original_key, checksum,
  byte_size, mime_type, created_at, completed_at, failure_code,
  processing_version, deleted_at
)
INDEX photos(owner_id, created_at DESC, photo_id)

photo_variants(
  photo_id UUID, kind, object_key, width, height, byte_size,
  PRIMARY KEY(photo_id, kind)
)

outbox(
  event_id UUID PK, aggregate_id UUID, event_type, payload JSONB,
  created_at, published_at, attempts
)
INDEX outbox(created_at) WHERE published_at IS NULL

processed_events(event_id UUID PK, consumer, processed_at)
device_tokens(user_id UUID, token_hash, provider, active, updated_at)
```

Photo status is `pending_upload -> uploaded -> processing -> ready | failed | deleted`.
Each stage also has a version and completion record so retries cannot publish stale output.
Store timestamps in UTC. Do not put image bytes or raw device tokens in PostgreSQL.

```text
POST /v1/photos
  Auth: user token. Body: filename, declared type, byte_size, checksum.
  Result: 201 {photo_id, upload_url, expires_at}; requires Idempotency-Key.

POST /v1/photos/{id}/complete
  Auth: owner. Verify object exists, size and checksum. Idempotent.
  Result: 202 {photo_id, status:"uploaded"}.

GET /v1/photos?cursor=...
  Auth: owner. Keyset pagination by (created_at, photo_id).
  Result: photo metadata and authorized variant URLs.

GET /v1/photos/{id}
  Auth: owner. Returns status, failure code, and variant URLs when ready.

DELETE /v1/photos/{id}
  Auth: owner. Mark deleted, enqueue object cleanup; idempotent.
```

Upload URLs expire quickly and are restricted to one generated object key. `complete` checks
the actual object, not the client’s claim. The worker pipeline is asynchronous, so `202` means
accepted for processing, not ready.

## 5. REQUEST FLOWS

Upload:

```text
 Client          Upload API        PostgreSQL        Object storage
    │─ create ───▶│                   │                    │
    │             │─ insert pending ─▶│                    │
    │◀─ URL + id ─│                   │                    │
    │──────────────── signed PUT ─────────────────────────▶│
    │─ complete ─▶│─ verify HEAD ─────────────────────────▶│
    │             │─ status + outbox ─▶│                    │
    │◀─ 202 ──────│                   │                    │
```

Processing and notification:

```text
 Outbox relay     Queue       Worker        PostgreSQL      APNs/FCM
      │             │            │               │               │
      │─ event ────▶│            │               │               │
      │             │─ deliver ─▶│               │               │
      │             │            │─ claim stage ─▶│               │
      │             │            │─ scan / strip / thumbnail     │
      │             │            │─ save variants ──────────────▶│
      │             │            │─ stage status + outbox ──────▶│
      │             │◀─ next stage event ────────│               │
      │             │─ notify job ─▶ notification worker          │
      │             │                            │── push ───────▶│
      │             │◀─ ack after durable result ─────────────────│
```

The queue delivers at least once. A worker claims a stage with a conditional update, writes to
deterministic versioned object keys, then records the stage result and next event in one
PostgreSQL transaction. A crash can cause a retry, but not a second logical variant or completion
notification.

## 6. DECISIONS

```text
D1  Upload directly to object storage
    Context   : 5 MB average files, 2.5 TB/day on holiday bursts (A1, A2)
    Options   : (a) stream through Node.js API  (b) short-lived signed upload URL
    Chosen    : (b)
    Because   : the API avoids proxying 2.5 TB/day and its related bandwidth and connection load
    Gave up   : immediate API control over the full byte stream; verify object after upload
    Revisit if: storage cannot enforce the required signed-upload constraints

D2  PostgreSQL control plane plus managed work queue
    Context   : 3 engineers, existing PostgreSQL, 2M stage messages/day in burst (N3, A2)
    Options   : (a) self-run Kafka  (b) managed queue with PostgreSQL outbox
    Chosen    : (b)
    Because   : 2M messages/day is about 23/s averaged over a burst day; replayable Kafka is
                not required by the stated access patterns
    Gave up   : a long-lived event log with easy arbitrary replay
    Revisit if: independent consumers need retained replay or sustained throughput exceeds
                the chosen queue's verified limits

D3  At-least-once processing with idempotent stages
    Context   : worker crashes and duplicate deliveries must not corrupt photos (N1, N4)
    Options   : (a) attempt exactly-once end to end  (b) dedupe and conditional transitions
    Chosen    : (b)
    Because   : external object storage and push calls cannot share a transaction with PostgreSQL
    Gave up   : simpler handler code; each stage needs a stable event key and durable claim
    Revisit if: a stage becomes non-idempotent and cannot be wrapped by a natural unique key

D4  Keep stages as worker modules in one Node.js codebase
    Context   : small team operating a multi-step pipeline (N3, F2)
    Options   : (a) separate service per stage  (b) modular API and worker deployment
    Chosen    : (b)
    Because   : 5.8 photos/s during the assumed burst day does not require independent services
    Gave up   : per-stage release autonomy and isolation
    Revisit if: one stage needs a different runtime or sustained scaling profile

D5  Push is a retryable final stage, not part of photo completion
    Context   : push provider can be delayed or unavailable (F3, N4)
    Options   : (a) block `ready` on push success  (b) persist `ready`, retry notification separately
    Chosen    : (b)
    Because   : a provider outage must not make successfully processed media appear incomplete
    Gave up   : guaranteed immediate delivery; APNs/FCM delivery is best effort
    Revisit if: product requires another user-visible completion channel with stronger delivery
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies       Zones   Failover             Tested
Upload API         2+           2+      health checks        instance kill
Worker fleet       2+           2+      queue redelivery     worker kill
PostgreSQL         primary+rep   2+      managed promotion   failover drill
Object storage     managed      provider provider behavior   restore drill
Managed queue      managed      provider provider behavior   redelivery drill
Push provider      1 per device -       retry later          outage exercise
Cloud region       1            -       restore elsewhere   restore drill
On-call knowledge  2+ engineers -       documented runbooks  handoff exercise
```

Push providers and a region are accepted dependencies: notification delay is allowed (A5); a
region loss requires restore elsewhere (A6), so it is not active-active.

```text
# Component       Failure             Effect              Detect          Mitigate
1 Upload API      slow or down         uploads fail        5xx, latency    multi-zone; shed load
2 PostgreSQL      failover or slow     state writes stall  pool, lag       HA primary; bound pools
3 Object storage  timeout or bad data  upload/worker stalls checksum check retry; quarantine
4 Queue           outage or backlog    processing delayed  oldest age      durable outbox; scale workers
5 Scanner         timeout or crash     photo stays pending stage age       bounded retry; DLQ
6 Image library   malformed image      worker crash/DoS    failure codes   sandbox and resource limits
7 Push provider   slow, reject token   push delayed/missed provider errors disable bad token; retry 5xx
8 Region          unavailable          app unavailable     health checks   restore in second region
```

Top edge cases:

```text
#   Edge case                                  Handling
E1  Client retries create after timeout        Idempotency key returns the same photo and URL state
E2  Upload URL used but client never completes  Expiry sweep removes pending row and orphan object
E3  Same queue event delivered twice            Unique event claim and conditional stage transition
E4  Thumbnail succeeds, DB update fails         Deterministic output key; retry verifies and records it
E5  EXIF stripping fails after scan             Keep original private; retry strip stage independently
E6  Photo is deleted while workers are running  Version/status check prevents publishing new variants
E7  Malformed or decompression-bomb image       CPU, memory, dimension and time limits; quarantine
E8  Push accepted but worker times out          Retry with stable notification key; duplicates remain possible
E9  Holiday queue grows beyond capacity         Alert on oldest age; cap intake or defer low-priority work
E10 User has no valid device token              Mark notification skipped; photo remains ready
```

Residual risk: a regional outage stops service until recovery in another region. The design has no
stated regional RTO requirement; set one before launch.

## 8. SECURITY AND ABUSE

```text
Threat                         Control
Cross-user photo access        Check owner on every API and signed URL request
Malware or disguised file      Inspect magic bytes; scan before derivatives are published
Image parser exploit           Patched libraries, sandboxed worker, no network egress
EXIF location leakage          Strip metadata from every served derivative; keep original private
Oversized upload or bill abuse Per-user quotas, size limits, upload rate limit, lifecycle cleanup
Credential theft               Short-lived URLs, workload identity, encrypted secrets and rotation
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Run the Node.js API and worker modules as separate autoscaled container deployments. Use
multi-zone PostgreSQL, private object storage, and a managed queue. Keep the API public behind
TLS and rate limits; workers access storage and databases with least-privilege workload identity.
Verify provider quotas, queue semantics, signed-upload constraints, and database failover behavior.

```text
Data class       Store             Backup                    RPO       RTO   Test
Photo originals  Object storage    versioning + locked copy  accepted  4 h   restore sample
Derivatives      Object storage    rebuild from original      1 day     8 h   rebuild sample
Metadata/outbox  PostgreSQL        PITR + isolated export     5 min     1 h   restore drill
Device tokens    PostgreSQL        PITR; expire stale tokens  5 min     1 h   restore drill
```

RPO/RTO values are proposed targets, not provider guarantees. Confirm that backup and restore
configuration meets them. Originals need a separately protected copy if loss is unacceptable;
replication within one provider is not by itself a backup.

Cost drivers are original and derivative storage, upload and download bandwidth, image-worker
CPU, malware scanning, queue requests, and backup copies. Price these with the selected provider’s
calculator and measured image sizes; no provider was specified.

## 10. OPERATIONS

```text
SLI/SLO : upload completion success and latency; processing completion age; push attempt outcome.
          Proposed: 99.9% of valid uploads accepted monthly; 99% processed within 30 min.
Alert   : queue oldest-message age > 15 min; DLQ > 0; DB pool saturation; worker OOM;
          upload checksum mismatch; notification failure spike.
Rollout : expand-and-contract PostgreSQL migrations; canary worker version on a small queue slice;
          preserve old event readers during rollout.
Runbooks: queue drain, replay DLQ, restore photo metadata, purge orphaned objects,
          disable a bad image-library release, rotate push credentials.
```

The 30-minute processing target is an assumption to validate against measured scan and thumbnail
costs. Scale workers using oldest-message age and CPU saturation, with bounded per-worker
concurrency to protect PostgreSQL and object storage.

## 11. CODE SKELETON

Framework-neutral TypeScript; modules share one repository and deploy as API and worker processes.

```typescript
type Stage = "scan" | "strip_exif" | "thumbnail" | "notify";

interface PhotoRepo {
  createPending(input: CreatePhoto, idempotencyKey: string): Promise<Photo>;
  verifyUpload(id: string, size: number, checksum: string): Promise<void>;
  claimStage(id: string, stage: Stage, version: number): Promise<boolean>;
  finishStage(id: string, stage: Stage, result: StageResult): Promise<void>;
}

interface ObjectStore {
  head(key: string, timeoutMs: number): Promise<ObjectInfo>;
  read(key: string, timeoutMs: number): Promise<Readable>;
  write(key: string, body: Readable, opts: WriteOptions): Promise<void>;
}

interface Queue {
  publish(event: PhotoEvent, timeoutMs: number): Promise<void>;
  ack(messageId: string): Promise<void>;
  deadLetter(messageId: string, reason: string): Promise<void>;
}

// Upload completion and outbox insert are one SQL transaction (D2).
async function completeUpload(id: string, userId: string): Promise<void> {
  const object = await objectStore.head(originalKey(id), 2_000);
  await db.transaction(async tx => {
    await tx.photos.markUploadedAndInsertOutbox(id, userId, object); // D1, D2
  });
}

// At-least-once delivery: retry is safe because claim and output key are stable (D3).
async function handleStage(event: PhotoEvent): Promise<void> {
  if (!await repo.claimStage(event.photoId, event.stage, event.version)) return;
  try {
    const result = await processors[event.stage](event);
    await db.transaction(async tx => {
      await tx.photos.finishStage(event.photoId, event.stage, result);
      await tx.outbox.insert(nextEvent(event, result)); // D3
    });
  } catch (err) {
    throw retryableOrPermanent(err); // capped retries, then DLQ
  }
}
```

## 12. EVOLUTION

At 10x the holiday volume, the assumed rate becomes 58 photos/s and 20M stage messages/day.
First verify scanner and image-transform throughput, then scale worker concurrency and queue
partitions/quotas. If PostgreSQL outbox polling becomes a bottleneck, use indexed batch claims
and short transactions before introducing a separate event log.

Revisit retention once original storage approaches the planned 91 TB/year. Open questions:
required original-photo retention, maximum upload size, whether the push must include a thumbnail,
and the target recovery time after a region failure.
