<!-- scenario: S-29 | agent: claude | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 158 | skill: 011ba06
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 157.7, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:57Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
# Photo backup pipeline: archwright design

Mode: greenfield. Depth: standard. Scale tier: small on average, bursty.
Platform: not stated, so AWS is assumed (A6), with Azure and Google Cloud equivalents in section 9.
The traffic figures are yours. Everything labeled A is my assumption.

SUMMARY
- The app uploads straight to object storage. The storage event feeds one queue, and one Node.js worker type scans, strips, and makes thumbnails.
- PostgreSQL stays the source of truth. The queue absorbs the 10x burst, and workers scale from 4 to 32 tasks.
- The choices that matter most are one worker instead of a service per step (D2), and what "EXIF stripping" means for a backup product (D4).

Follows: C4 container view, valet key (D1), queue-based load leveling and competing consumers (D3), transactional outbox and idempotent consumer (D5), RFC 9457 errors, SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                               Target or measure
 F1  func   upload a photo from the phone             resumable per photo, safe to retry
 F2  func   make thumbnails                           3 sizes per photo
 F3  func   virus-scan before anything is served      no unscanned file is ever downloadable
 F4  func   strip EXIF                                served files carry no GPS or device data
 F5  func   push when processing finishes             grouped per user (D6)
 N1  perf   upload finished -> photo ready            p95 < 2 min normal, < 30 min in a burst
 N2  durab  an uploaded photo is never lost           RPO 0 for a zone loss
 N3  avail  upload API                                99.9% per month (about 43 min)
 N4  team   three engineers, Node.js and PostgreSQL   no cluster to operate
 N5  secur  photos are private to their owner         check on every object; short-lived URLs
```

Non-goals: video, albums and sharing, face or object search, multi-region.

Assumptions:
- A1: the busiest hours run at 3x that day's average, for up to 4 hours.
- A2: one photo costs 4 vCPU-seconds in total. **Load-test this first, because worker sizing depends on it.**
- A3: thumbnails add 0.3 MB per photo.
- A4: 10 days a year run at the 10x level.
- A5: the maximum file is 50 MB. Formats are JPEG, PNG, WebP, and HEIC.
- A6: AWS, one region, three zones.

## 2. NAPKIN MATH

```text
 normal rate : 50,000 / 86,400 = 0.58 photos/s        x3 (A1) = 1.74/s at peak
 burst rate  : 500,000 / 86,400 = 5.8 photos/s        x3 (A1) = 17.4/s at peak
               -> small for any queue or for PostgreSQL; no streaming platform needed
 bandwidth   : 17.4/s x 5 MB = 87 MB/s = 0.7 Gbit/s
               -> keep photo bytes out of the API (D1)
 CPU, normal : 1.74/s x 4 s (A2) = 7 vCPU             -> floor of 4 tasks x 2 vCPU = 8 vCPU
 CPU, burst  : 17.4/s x 4 s = 70 vCPU with no waiting -> cap at 32 tasks x 2 = 64 vCPU = 16/s
 burst wait  : scale-up lag 300 s x (17.4 - 2)/s      = 4,620 photos queued
               over the cap: 14,400 s x (17.4 - 16)/s = 20,160 photos queued
               24,780 / 16 = 1,549 s, about 26 min    -> inside the 30 min target (N1)
 storage     : 365 + 10 x 9 extra (A4) = 455 day-equivalents a year
               455 x 250 GB = 114 TB/yr photos; 455 x 15 GB = 6.8 TB/yr thumbnails
               -> storage dominates long-term cost, not compute
 rows        : 455 x 50,000 = 22.8M/yr x 1 KB = 23 GB/yr  -> one PostgreSQL primary is enough
 DB writes   : 17.4/s x 4 writes per photo = 70/s         -> not a design driver
```

## 3. ARCHITECTURE

```text
 Mobile app
    │ 1 POST /photos (sync)          │ 2 PUT bytes, signed URL (sync)
    ▼                                ▼
 ┌──────────────────────────┐     ┌──────────────────────────┐
 │ API (Node.js, 3 tasks)   │     │ Raw bucket (private)     │
 └────────────┬─────────────┘     └────────────┬─────────────┘
              │ SQL (sync)                     │ 3 ObjectCreated event (async)
              ▼                                ▼
 ┌──────────────────────────┐     ┌──────────────────────────┐
 │ PostgreSQL               │     │ Queue: photo-process     │──▶ DLQ after 5 tries
 │ photos, notifications    │     │ (at least once)          │
 └────────────▲─────────────┘     └────────────┬─────────────┘
              │ 6 status + notification        │ 4 long poll
              │   in one transaction           ▼
              │                   ┌──────────────────────────┐
              ├───────────────────│ Worker (4 to 32 tasks)   │
              │                   │ scan, strip, thumbnails  │──▶ 5 Clean bucket ──▶ CDN ──▶ app
              │                   └──────────────────────────┘
              │ 7 poll due rows
 ┌────────────┴─────────────┐
 │ Notifier (2 tasks)       │──▶ 8 APNs / FCM ──▶ phone
 └──────────────────────────┘
```

API, worker, and notifier are one repository and one codebase with three start commands. The worker image also carries ClamAV and exiftool.

```text
 #   From -> To             Style  Timeout  Retry            Idempotent by      On failure
 C1  App -> API             sync   10 s     client backoff   user + sha256      app retries later
 C2  App -> Raw bucket      sync   client   client backoff   key + checksum     request a new URL
 C3  Raw bucket -> Queue    async  -        provider         photo id in key    reconciler finds it
 C4  Queue -> Worker        async  5 min    5 tries          status check       DLQ and alert
 C5  Worker -> buckets      sync   20 s     SDK, 2x          fixed output keys  message is retried
 C6  API, Worker -> DB      sync   2 s      none in place    conditional write  503, or queue retry
 C7  Notifier -> APNs/FCM   sync   5 s      5x backoff       collapse id        mark failed
```

## 4. DATA MODEL AND API

```sql
CREATE TABLE photos (
  id           uuid PRIMARY KEY,
  user_id      uuid NOT NULL REFERENCES users(id),
  sha256       bytea NOT NULL,             -- hash of the original bytes, sent by the app
  size_bytes   bigint NOT NULL,
  content_type text NOT NULL,
  status       text NOT NULL,              -- pending | ready | rejected | failed | expired
  reason       text,                       -- malware, corrupt, too_many_pixels
  taken_at     timestamptz,                -- read from EXIF before stripping (D4)
  created_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz,
  UNIQUE (user_id, sha256)                 -- the same photo twice is one row
);
CREATE INDEX photos_timeline ON photos (user_id, taken_at DESC, id) WHERE status = 'ready';
CREATE INDEX photos_pending  ON photos (created_at) WHERE status = 'pending';

CREATE TABLE notifications (               -- transactional outbox (D5)
  photo_id     uuid PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  user_id      uuid NOT NULL,
  outcome      text NOT NULL,              -- ready | rejected | failed
  created_at   timestamptz NOT NULL DEFAULT now(),
  lease_until  timestamptz,
  attempts     int NOT NULL DEFAULT 0,
  sent_at      timestamptz,
  failed_at    timestamptz
);
CREATE INDEX notifications_due ON notifications (user_id, created_at)
  WHERE sent_at IS NULL AND failed_at IS NULL;

-- also: device_tokens(user_id, token, platform)
```

Object keys: `raw/{photoId}`, `clean/{photoId}/master`, `clean/{photoId}/thumb-{256|1024|2048}.webp`.

```text
POST /photos                                                    F1, decision D1
 Auth     : user token
 Input    : {sha256, size_bytes, content_type}
 Limits   : at most 500 pending photos per user, else 429 with Retry-After
 Steps    : 1 validate type and size (A5)                       -> 400 or 413
            2 insert, or fetch the existing row for (user_id, sha256)
            3 if pending or expired, set pending and sign a PUT URL for 15 min; the signature
              covers key, length, type, and checksum
 Response : 201 {id, status, upload_url}, or 200 {id, status} if already processed
 Retry    : safe, the unique constraint is the idempotency key

GET /photos?cursor=   timeline, keyset paged; signed CDN URLs; ready photos only
GET /photos/{id}      status and URLs; 404 if it belongs to another user (N5)
DELETE /photos/{id}   hides the row now; a purge job removes objects, copies, and the row

Worker: photo-process                                           F2 F3 F4, decisions D2 D5
 Steps    : 1 load the row; if not pending, delete the message and stop
            2 download raw; check size and magic bytes
            3 virus scan. Infected -> rejected. Scanner error -> retry, never "clean"
            4 read taken_at, then strip metadata without re-encoding (D4)
            5 write 3 thumbnails and the master to fixed keys in the clean bucket
            6 one transaction: status = ready + notification row
            7 tag the raw object processed=true, delete the message
 Limits   : 60 s hard limit per photo, 100 megapixels, 2 photos at once per task

Reconciler (every 15 min, under a PostgreSQL advisory lock)
 Pending over 1 h and raw object exists   -> enqueue it again
 Pending over 7 days and no raw object    -> mark expired
```

## 5. REQUEST FLOWS

```text
   App           API           Raw store     Queue         Worker        Postgres
    │─ POST ─────▶│             │             │             │             │
    │             │─ INSERT photo ───────────────────────────────────────▶│
    │◀╌ 201+URL ╌╌│             │             │             │             │
    │─ PUT bytes ──────────────▶│             │             │             │
    │             │             │── event ───▶│             │             │
    │             │             │             │◀─ receive ──│             │
    │             │             │◀─ GET raw ────────────────│             │
    │             │             │             │             │ scan, strip │
    │             │             │             │             │ PUT outputs │
    │             │             │             │             │─ COMMIT ───▶│
    │             │             │             │◀─ delete ───│             │
```

The app never calls "upload complete". Phones suspend apps in the middle of an upload, so the storage event is the signal.

Photo lifecycle:

```text
 pending ──▶ ready      worker commit
    ├──────▶ rejected   malware found
    ├──────▶ failed     corrupt or unsupported file; permanent, so no retries
    └──────▶ expired    no upload within 7 days; a new POST returns it to pending
```

Notifier, every 10 seconds: find users whose newest unsent row is over 30 s old, or whose oldest is over 5 min old. Lease those rows, send one push ("42 photos backed up"), and set `sent_at`.

The app should not offer "free up space on this phone" until a photo is `ready`.

## 6. DECISIONS

```text
D1  Upload path
    Context   : 5 MB photos, 87 MB/s at burst peak (F1, N3)
    Options   : (a) upload through the API  (b) signed URL straight to object storage
    Chosen    : (b)
    Because   : 0.7 Gbit/s through Node.js would size the API for bytes; with (b) it only
                handles about 17 small requests/s
    Gave up   : inspecting bytes during upload; checks happen in the worker instead
    Revisit if: over 2% of uploads fail on mobile networks -> multipart uploads

D2  One worker instead of a service per step
    Context   : scan, strip, and thumbnails for each photo (F2, F3, F4, N4)
    Options   : (a) a queue and service per step  (b) one worker runs the steps in order
                (c) a managed workflow engine
    Chosen    : (b)
    Because   : the scan must gate the other steps, so little can run in parallel; (a) downloads
                each 5 MB file 3 times and gives three engineers (N4) three services to run
    Gave up   : scaling steps separately; a retry repeats about 4 s of work (A2)
    Revisit if: one step exceeds 70% of CPU time, or a slow step such as AI tagging is added
                -> give that step its own queue

D3  Event transport
    Context   : 17.4 events/s at peak; an upload must be noticed even if the app dies (N1, N2)
    Options   : (a) job table in PostgreSQL (pg-boss)  (b) managed queue  (c) Kafka
    Chosen    : (b)
    Because   : storage publishes to it directly, so no code of ours sits between upload and
                event; at 17.4/s with one consumer type, nothing needs Kafka's replay
    Gave up   : a new service to learn, and enqueueing inside a database transaction
    Revisit if: 3 or more independent consumers need the same events -> add a pub/sub topic

D4  What EXIF stripping does to the backup
    Context   : a backup should keep the photo intact, but F4 removes metadata
    Options   : (a) strip and delete the original at once  (b) strip losslessly, save the capture
                date in the database, delete the original after 7 days  (c) keep originals forever
    Chosen    : (b)
    Because   : F4 asks for removal and (c) would keep GPS data; without taken_at the timeline
                cannot sort; 7 days costs only 7 x 250 GB = 1.75 TB and allows reprocessing
    Gave up   : users cannot get location or camera data back from their backup
    Revisit if: the owner says stripping is only for served or shared copies -> choose (c)

D5  Reliable completion and duplicates
    Context   : the queue can deliver twice; a push must not be lost or doubled (F5, N2)
    Options   : (a) update the row, then publish an event  (b) status and outbox row in one
                transaction, guarded by status = 'pending'
    Chosen    : (b)
    Because   : (a) loses the push if a worker dies between its 2 writes; (b) makes the second
                delivery update 0 rows and stop
    Gave up   : up to 10 s of polling delay, and a table to prune
    Revisit if: the notification query exceeds 100 ms at p95 -> publish through a queue

D6  Push grouping
    Context   : F5 asks for a push when processing finishes; bursts come in batches
    Options   : (a) one push per photo  (b) one per user after 30 s of quiet, 5 min at most
    Chosen    : (b)
    Because   : 300 holiday photos would mean 300 pushes under (a), and users would mute the app
    Gave up   : at least 30 s of extra delay; the app still shows each photo's status
    Revisit if: product wants strict per-photo pushes -> set the quiet window to 0 and send per row

D7  Virus scanner
    Context   : every file is scanned before it is served (F3)
    Options   : (a) ClamAV daemon beside the worker  (b) the cloud provider's managed scan
    Chosen    : (a)
    Because   : it fits inside A2's 4 s budget with no per-GB scan fee on 114 TB/yr
    Gave up   : we own signature updates and over 1 GB of memory per task (measure it)
    Revisit if: scanner upkeep causes over 1 incident a quarter -> price option (b)
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component        Copies    Zones  Failover            Tested          SPOF?  Fix or accepted risk
Load balancer    managed   3      provider            n/a             no
API              3         3      health checks       kill test       no
PostgreSQL       1+1       2      standby promotion   failover drill  no     brief 503s; app retries
Object storage   managed   3      provider            n/a             no
Queue            managed   3      provider            n/a             no
Workers          4 to 32   3      redelivery          kill test       no
Notifier         2         2      row lease           kill test       no
APNs / FCM       external  -      none                -               yes    accepted: push is late
Region           1         -      restore elsewhere   no              yes    accepted by N3
```

Upload API path, with assumed component figures: 99.99% x 99.95% x 99.99% = 99.93%, above N3.

```text
 # Component    Failure          Effect                  Detect               Mitigate
 1 PostgreSQL   down or failing  uploads get 503;        connection errors    workers stop polling so
                over             processing pauses                            tries are not used up
 2 Scanner      dead or stale    photos wait             scan errors,         fail closed; restart task;
                signatures                               signature age        alert at 48 h old
 3 Worker       crash or out     photo is retried        restart count        redelivery; pixel and
                of memory                                                     time limits
 4 Worker       bad deploy       photos pile up in DLQ   DLQ count > 0        roll back, replay the DLQ
 5 Queue event  lost or late     photo stuck pending     pending over 1 h     reconciler (section 4)
 6 Worker pool  slow or capped   ready time grows        oldest message age   raise the cap; photos
                                                                              stay safe in raw
 7 APNs / FCM   down or slow     push late               send error rate      backoff; status in app
 8 Strip step   wrong output     GPS leaks or image      sampled re-check     raw kept 7 days;
                                 is damaged              of outputs           reprocess
```

Edge cases:

```text
 #   Edge case                                  Handling                         Test
 E1  Same event delivered twice                 conditional update (D5)          replay a message
 E2  DLQ photo's raw file expires, so it is     expiry applies only to objects   fail a photo, check
     lost for good                              tagged processed=true            that raw is kept
 E3  New user imports 20,000 old photos         500 pending limit per user       two-user load test
 E4  Tiny file that expands to a huge image     100 megapixel limit, 60 s limit  bomb file fixture
 E5  Photo appears sideways after stripping     keep orientation, color profile  rotated fixture
 E6  Crash after the push, before sent_at       same collapse id replaces it     kill the notifier
 E7  User deletes a photo during processing     commit updates 0 rows; purge     delete mid-job
                                                removes any outputs
```

Residual risk: a region outage stops the service. ClamAV also cannot catch every malicious file, so image decoding is isolated (section 8).

## 8. SECURITY AND ABUSE

```text
 Threat                            Control
 Reading another user's photos     owner check on every request; private buckets; short signed URLs
 Swapping a file after its scan    checksum is part of the signed upload, so only those bytes fit
 Exploit in an image decoder       workers have no internet route except a signature mirror; run as
                                   non-root; role limited to two buckets and one queue
 Malware reaching a user           only the clean bucket is behind the CDN (F3)
 Location data leaking             strip before serving; never log EXIF values
 Storage abuse                     per-user quota, request limits, signed size limit
 Account or operator mistakes      versioned bucket; copy in a separate account
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting: serverless containers in one region and three zones. Nothing in section 2 justifies Kubernetes for three engineers (N4).

```text
Role: event transport     weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Managed queue                 5    5    5    5    2    3    46.5  strong fit
PostgreSQL jobs (pg-boss)     3    4    4    5    5    5    40.0  strong fit
Managed Kafka                 3    2    5    2    4    2    30.0  acceptable
Stops fitting when: several independent consumers need replay of the same events

Role: worker compute      weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Serverless containers         5    4    4    3    4    4    41.5  strong fit
Functions                     3    5    5    3    2    3    37.5  acceptable
Kubernetes                    4    1    4    3    5    2    31.0  acceptable
Stops fitting when: steady worker load makes reserved VMs clearly cheaper
```

Functions lose mainly because the scanner loads a large signature set on every cold start.

```text
 Component          AWS                        Azure                     Google Cloud
 API, workers       ECS Fargate                Container Apps            Cloud Run
 Object storage     S3                         Blob Storage              Cloud Storage
 Event and queue    S3 events -> SQS + DLQ     Event Grid -> Service Bus Pub/Sub
 Database           RDS PostgreSQL, Multi-AZ   Database for PostgreSQL   Cloud SQL
 CDN                CloudFront                 Front Door                Cloud CDN
 Secrets            Secrets Manager            Key Vault                 Secret Manager
```

Data protection:

```text
Data class       Store        Backup                        Places            RPO     RTO   Tested
Clean masters    S3           versioning + replication to   3 zones + second  0 zone  4 h   quarterly
                              a cold tier                   account           15 min  each  restore
Raw originals    S3           none; kept 7 days after       3 zones           0 zone  n/a   n/a
                              processing
Photo metadata   PostgreSQL   point-in-time + daily export  2 zones + second  0 zone  1 h   quarterly
                                                            account           5 min   each  restore
Thumbnails       S3           none; rebuilt from masters    3 zones           n/a     days  rebuild
```

Two RPO values mean zone loss first, then loss of the main account. The RTO for masters is per photo; restoring everything takes much longer.

Cost drivers, largest first:
1. **Stored photos:** 114 TB more each year, plus the second copy. Move masters to an infrequent-access tier after 30 days.
2. **CDN egress:** serve thumbnails by default, and masters only on request.
3. **Worker CPU:** 50,000 x 4 s = 56 vCPU-hours of work on a normal day. The 8 vCPU floor bills 192, so lower it if N1 can relax.
4. **NAT data processing:** avoid it with an S3 gateway endpoint.

Verify against vendor docs: prices, container vCPU quota (64 or more needed), queue retention limits, replication time, and minimum storage durations.

## 10. OPERATIONS

```text
 SLI   : share of uploads that become ready within 2 min; success rate of POST /photos
 SLO   : 95% within 2 min on normal days, 30 min in bursts (N1); 99.9% API success (N3)
 Page  : oldest message over 30 min; API error budget burning fast; database down
 Ticket: DLQ over 0; signatures over 48 h old; pending over 1 h; push failures over 5%
 Scale : on backlog per task; add tasks when it would take over 60 s to clear
 Deploy: rolling for the API; one worker task as canary; expand-and-contract migrations
 Runbook hooks: replay the DLQ, reprocess a date range from raw, database failover, scanner down
```

Before each holiday, replay 500,000 synthetic photos in staging, confirm the vCPU quota, and raise the worker floor in advance.

Build order:
1. Upload, queue, and a worker that scans and strips.
2. Thumbnails and the CDN.
3. Notifier.
4. Reconciler, DLQ replay, and the burst test. **Finish these before launch.**

## 11. CODE SKELETON

TypeScript on Node.js. `...` marks omitted plumbing.

```text
 src/api/       routes, auth, URL signing          start: node dist/api.js
 src/worker/    consumer, processPhoto             start: node dist/worker.js
 src/notifier/  outbox polling, push               start: node dist/notifier.js
 src/core/      ports and photo rules, no vendor imports
 src/adapters/  s3, sqs, postgres, clamav, exiftool, sharp, apns, fcm
```

```ts
// core/ports.ts
export type Outcome =
  | { status: "ready"; takenAt: Date | null }
  | { status: "rejected" | "failed"; reason: string };

export interface Scanner {
  // Throws on scanner error. Never report an error as clean (F3).
  scan(path: string, signal: AbortSignal): Promise<"clean" | "infected">;
}
export interface PhotoRepo {
  find(id: string): Promise<{ id: string; status: string } | null>;
  finish(id: string, outcome: Outcome): Promise<boolean>;
}

// worker/processPhoto.ts: throwing means "retry"; returning means "delete the message"
export async function processPhoto(id: string, d: Deps): Promise<void> {
  const photo = await d.photos.find(id);
  if (!photo || photo.status !== "pending") return;       // D5: duplicate or deleted

  const signal = AbortSignal.timeout(60_000);             // E4
  await withTempDir(async (dir) => {
    const outcome = await run(id, dir, d, signal);
    await d.photos.finish(id, outcome);                   // D5: false means already finished
    if (outcome.status === "ready") await d.store.tagRawProcessed(id);   // E2
  });
}

async function run(id: string, dir: string, d: Deps, signal: AbortSignal): Promise<Outcome> {
  const raw = await d.store.downloadRaw(id, dir, signal);
  if ((await d.scanner.scan(raw, signal)) === "infected")
    return { status: "rejected", reason: "malware" };     // D2: the scan gates all other work
  try {
    const takenAt = await d.metadata.readTakenAt(raw, signal);     // D4: before stripping
    const master = await d.metadata.strip(raw, dir, signal);       // E5: keeps orientation, ICC
    const thumbs = await d.images.thumbnails(master, [256, 1024, 2048], signal);
    await d.store.putClean(id, master, thumbs, signal);            // fixed keys: safe to repeat
    return { status: "ready", takenAt };
  } catch (e) {
    if (e instanceof BadImageError) return { status: "failed", reason: e.code };  // permanent
    throw e;                                                       // transient: queue retries
  }
}

// adapters/postgres/photoRepo.ts: D5, status and outbox row in one transaction
async function finish(id: string, o: Outcome): Promise<boolean> {
  return tx(pool, async (c) => {
    const { rows } = await c.query(
      `UPDATE photos SET status = $2, reason = $3, taken_at = $4, finished_at = now()
        WHERE id = $1 AND status = 'pending' RETURNING user_id`,
      [id, o.status, "reason" in o ? o.reason : null, "takenAt" in o ? o.takenAt : null]);
    if (rows.length === 0) return false;
    await c.query(
      `INSERT INTO notifications (photo_id, user_id, outcome) VALUES ($1, $2, $3)`,
      [id, rows[0].user_id, o.status]);
    return true;
  });
}

// worker/main.ts: do not use up tries while a dependency is down (failure 1)
while (!shuttingDown) {                                   // SIGTERM sets this; finish current work
  if (!(await healthy(db, scanner))) { await sleep(5_000); continue; }
  const messages = await queue.receive({ max: 2, waitSeconds: 20, visibilitySeconds: 300 });
  await Promise.allSettled(messages.map(async (m) => {
    await processPhoto(photoIdFromKey(m), deps);
    await queue.delete(m);                                // only after success
  }));
}
```

Check HEIC early: the standard prebuilt `sharp` package may not decode iPhone HEIC files. You may need a custom libvips build, and HEVC licensing deserves a look.

## 12. EVOLUTION

- **10x sustained (500,000 a day):** the design holds. A 10x burst on top means 174 photos/s and about 700 vCPU, so CPU quota and cost break first. Move to spot or reserved capacity, and make thumbnails faster.
- **At that size:** about 230 GB of new rows a year. Partition `notifications` by date and consider partitioning `photos` by user.
- **New processing, such as AI tagging:** publish `photo.ready` to a topic and add a separate consumer, so slow work never delays backup.
- **Multi-region:** only if N3 rises above 99.9% or data residency requires it.

Open questions, with the default I used:
1. Should EXIF be removed from the backup itself, or only from served and shared copies? Default: from the backup, keeping only the capture date (D4). **Settle this before launch, because deleted originals cannot be recovered.**
2. Is one grouped push acceptable instead of one per photo? Default: yes (D6).
3. Which cloud do you run on today? Default: AWS (A6).

Checking note: the skill's calculator and lint scripts needed an approval I did not have, so I checked the arithmetic, tables, and layout by hand. The code is an uncompiled sketch.
