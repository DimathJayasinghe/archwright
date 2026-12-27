<!-- scenario: S-29 | agent: claude | variant: skill | run: 91
     date: 2026-12-27 | exit: 0 | seconds: 156 | skill: 062b458
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 91, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 155.9, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:20:59Z", "variant": "skill"} -->

# Photo backup pipeline: archwright design

Mode: greenfield. Depth: standard. Scale tier: small on request rate, large on storage.
Platform: not stated, so the design is neutral, with an AWS, Azure and Google Cloud mapping in section 9.
All numbers are your inputs, labeled assumptions, or arithmetic on them.

SUMMARY
- Phones upload straight to object storage. PostgreSQL holds photo state and the job queue. An autoscaled Node.js worker pool scans, strips, and makes thumbnails in one job per photo.
- You don't need Kafka or microservices: the holiday peak is about 17 photos/s. What needs care is worker CPU during bursts, storage growth of about 119 TB a year, and never losing a photo.
- The decision to confirm is EXIF (D4). Stripping it permanently removes data that a backup customer may expect to get back.

Follows: C4 container view, valet key (D3), queue-based load leveling and competing consumers (D1), idempotent consumer (D2), RFC 9457 errors, expand-and-contract migrations, SLOs.

```text
Constraint N1 (by request): event-driven backend
Simpler alternative       : process inside the upload request
Justified when            : work is slow, bursty, and can fail apart from the upload
Cost here                 : visible "processing" state, duplicate handling, queue monitoring
Fit at stated scale       : yes, for the 10x burst and 2 s of work per photo. No for an
                            event-streaming platform: 17.4 events/s at peak
```

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                               Target or measure
 F1  func   upload a photo, resumable on bad networks up to 200 MB per file
 F2  func   virus scan before anything is viewable    0 unscanned files served
 F3  func   strip EXIF from every photo               no GPS or device tags in served files
 F4  func   thumbnails                                2 sizes: 320 px and 1280 px
 F5  func   push when processing finishes             within 45 s of a batch finishing
 N1  style  event-driven (by request)                 no processing in the request path
 N2  avail  upload API                                99.5% per month (about 3.6 h budget)
 N3  speed  upload complete -> ready                  p95 < 60 s normal, < 15 min in burst
 N4  durab  a photo marked ready is not lost          RPO 0 zone loss, 15 min account loss
 N5  team   three engineers, Node.js + PostgreSQL     no new self-run stateful system
```

Non-goals: video, sharing, face or content search, multi-region serving.

Assumptions:
- A1: "10x burst" means 500,000 photos/day, on about 10 days a year.
- A2: the peak hour runs at 3x the daily average.
- A3: one photo occupies one worker slot for about 2 s. HEIC and very large images take longer. Measure this first.
- A4: a worker has 4 vCPU and 8 GB of memory and runs 4 photos at once, so it handles 2 photos/s.
- A5: thumbnails add 5% to storage.
- A6: a photo row with its indexes takes about 1 KB.
- A7: photos are kept until the user deletes them.

## 2. NAPKIN MATH

```text
 normal rate : 50,000 / 86,400                 = 0.58/s average; x3 (A2) = 1.74/s peak
 burst rate  : 500,000 / 86,400                = 5.79/s average; x3 (A2) = 17.4/s peak
               -> PostgreSQL can carry this queue; no broker is needed for throughput (D1)
 ingress     : 17.4/s x 5 MB                   = 87 MB/s, about 694 Mbit/s
               -> keep photo bytes out of the Node.js API (D3)
 workers     : normal peak 1.74 x 2 s          = 3.5 busy slots -> 2 workers (8 slots)
               burst peak  17.4 x 2 s          = 34.7 busy slots -> 12 workers (48 slots, 72%)
 no scaling  : (5.79 - 4.0) x 86,400           = about 154,000 photos behind per burst day
               -> autoscaling is required, not optional (D7)
 slow scale  : (17.4 - 4.0) x 300 s            = about 4,000 queued if scale-out takes 5 min
               4,000 / 24 per s                = about 170 s of work at 12 workers
               -> inside the 15 minute burst target (N3)
 storage/day : 50,000 x 5 MB                   = 250 GB; burst day 2.5 TB
 storage/yr  : 250 GB x 365 + 10 x 2.25 TB     = 113.75 TB; x1.05 (A5) = about 119 TB
               -> storage is the bill that keeps growing; the second copy doubles the bytes (D8)
 raw copies  : 250 GB x 30 days                = 7.5 TB held for the undo window (D4)
 rows/yr     : 18.25M + 4.5M = 22.75M x 1 KB   = about 23 GB; one primary is enough
 connections : API 3 x 10 + workers 12 x 3     = 66; set pool sizes explicitly
```

## 3. ARCHITECTURE

```text
 Mobile app
 │ 1 POST /photos (sync)      │ 2 PUT parts, signed URLs     ▲ 8 push
 │ 3 POST /complete (sync)    │   (direct, resumable)        │
 ▼                            ▼                              │
┌─ Load balancer             ┌─ Object storage: RAW bucket   │
│  public HTTPS              │  private, never served        │
└─ ─┬─                       └─ ─┬─                          │
    ▼                            │ 5 download                │
┌─ API, Node.js                  │                           │
│  3 instances, 3 zones          │                           │
│  auth, signed URLs, state      │                           │
└─ ─┬─                           │                           │
    │ 4 one transaction:         │                           │
    │   state + job              ▼                           │
    ▼                        ┌─ Workers, Node.js, 2 to 12    │
┌─ PostgreSQL + standby      │  clamd sidecar (scan)         │
│  photos                    │  exiftool (strip)             │
│  pg-boss jobs  ─ 5 job ───▶│  sharp/libvips (thumbnails)   │
│  notify_pending ◀─ 7 state─│                               │
└─ ─┬─                       └─ ─┬─                          │
    │                            │ 6 write stripped + thumbs │
    │                            ▼                           │
    │                        ┌─ Object storage: CLEAN bucket │
    │                        │  versioned; copied to a       │
    │                        │  second account (async)       │
    │                        └─ ─┬─                          │
    │                            └──▶ CDN, signed URLs ──▶ app
    ▼                                                        │
┌─ Scheduler (runs in the worker image)                      │
│  push flush 10 s, upload sweep 5 min, raw purge daily      │
└─ ───────────────────────── APNs / FCM ─────────────────────┘
```

This is one codebase and one image with two entry points: `api` and `worker`.

Communication map:

```text
 Event / call        From -> to            Style        On failure
 photo.uploaded      API or sweep -> job   async, 1+    5 retries with backoff, then dead letter
 photo.ready         worker -> pending row same txn     cannot be lost separately from state
 user batch done     scheduler -> APNs/FCM async, 1+    row stays, retried on the next tick
 upload bytes        app -> object storage sync         client resumes missing parts
```

## 4. DATA MODEL AND API

```sql
CREATE TABLE photos (
  id            uuid PRIMARY KEY,
  user_id       uuid NOT NULL REFERENCES users(id),
  sha256        bytea NOT NULL,             -- declared by client, verified by worker
  bytes         bigint NOT NULL CHECK (bytes BETWEEN 1 AND 209715200),
  state         text NOT NULL DEFAULT 'pending' CHECK (state IN
                ('pending','uploaded','ready','quarantined','failed','deleted')),
  reason        text,
  taken_at      timestamp,                  -- EXIF local time; often has no zone
  taken_offset  text,                       -- EXIF offset when present
  width int, height int,
  created_at    timestamptz NOT NULL DEFAULT now(),
  ready_at      timestamptz,
  raw_purged_at timestamptz
);
-- one live copy per user; a failed or deleted photo can be uploaded again
CREATE UNIQUE INDEX photos_dedupe ON photos (user_id, sha256)
  WHERE state IN ('pending','uploaded','ready');
CREATE INDEX photos_timeline ON photos (user_id, created_at DESC, id) WHERE state = 'ready';
CREATE INDEX photos_sweep ON photos (created_at) WHERE state = 'pending';
CREATE INDEX photos_purge ON photos (ready_at)
  WHERE state = 'ready' AND raw_purged_at IS NULL;

CREATE TABLE notify_pending (               -- one row per user with unsent results
  user_id uuid PRIMARY KEY, ready_n int NOT NULL, problem_n int NOT NULL,
  first_at timestamptz NOT NULL, last_at timestamptz NOT NULL, leased_until timestamptz
);
```

Object keys come from the photo ID, never from user input: `raw/{id}`, `clean/{id}/photo`, `clean/{id}/320.webp`, `clean/{id}/1280.webp`.

```text
 pending ──complete or sweep──▶ uploaded ──job succeeds──▶ ready
    │                              ├──virus found────────▶ quarantined
    │ 7 days, no object            └──bad file/retries───▶ failed (raw kept, replayable)
    ▼
 row removed                    any state ──user deletes──▶ deleted
```

```text
 POST /photos {sha256, bytes, type}    201 {id, partUrls} | 200 existing photo (dedupe)
 POST /photos/{id}/complete            202 {state} | 409 object missing | 422 size mismatch
                                       repeat calls return the current state
 GET  /photos?cursor=                  200 list with signed CDN URLs; ready photos only
 GET  /photos/{id}                     200 {state, reason}
 DELETE /photos/{id}                   204
 Errors: application/problem+json; 429 with Retry-After. Every query filters by user_id.
```

**Client rule:** the app shows "backed up", or offers to free local space, only once the state is `ready`. It never does so after the upload alone.

Consistency: photo state is read from the primary. CDN copies are immutable per photo ID. After a delete, a signed URL can still work until it expires (15 minutes).

## 5. REQUEST FLOWS

Upload:

```text
 App                 API                PostgreSQL          Raw bucket
  │─ POST /photos ───▶│                   │                   │
  │                   │─ insert pending ─▶│                   │
  │◀╌ id + part URLs ╌│                   │                   │
  │─ PUT parts ──────────────────────────────────────────────▶│
  │─ POST complete ──▶│                   │                   │
  │                   │─ finish multipart, check size ───────▶│
  │                   │─ BEGIN; state=uploaded; add job ─────▶│ (to PostgreSQL)
  │◀╌ 202 ╌╌╌╌╌╌╌╌╌╌╌╌│                   │                   │
```

If the app dies before calling `complete`, the 5-minute sweep looks for uploaded objects behind old `pending` rows and queues them the same way.

Processing one photo:

```text
 1  claim job; stop if state is no longer 'uploaded'
 2  download raw to local temp disk; hash while reading
 3  hash differs from sha256?        -> failed (checksum), no retry
 4  clamd scan of the local file     -> virus: quarantined, no retry
                                     -> scanner down: throw, retry later (fail closed)
 5  read taken_at, offset, size; strip metadata without re-encoding
 6  make 2 thumbnails from the stripped file
 7  write 3 objects to the clean bucket (same keys on every attempt)
 8  one transaction: state=ready WHERE state='uploaded'; bump notify_pending
```

Steps 3 to 7 all use the same local file. A client that overwrites the raw object with a still-valid URL cannot swap in unscanned bytes.

Push: every 10 s the scheduler leases rows that have been quiet for 30 s, or whose first result is 5 minutes old. It sends one push ("312 photos backed up"), then subtracts the counts it sent. Quiet time plus tick is at most 40 s, which meets F5.

## 6. DECISIONS

```text
D1  Job queue
    Context   : durable async work with retries (N1), small team (N5)
    Options   : (a) pg-boss on PostgreSQL  (b) managed cloud queue + outbox  (c) Kafka
    Chosen    : (a)
    Because   : 17.4 jobs/s at peak is small for PostgreSQL, and the state change and job commit
                in one transaction, so no outbox is needed. Scores 44.0 against 43.5 for (b):
                a near tie, broken by atomic enqueue and N5
    Gave up   : queue isolation; a database outage also stops processing
    Revisit if: queue work uses > 20% of database CPU, or peak passes 200 jobs/s -> (b)

D2  Pipeline shape
    Context   : scan, strip, and thumbnails for each photo (F2, F3, F4)
    Options   : (a) one job per photo, steps in order  (b) one queue and service per step
    Chosen    : (a)
    Because   : all steps need the same 5 MB file and scan must come first. (b) downloads it 3
                times (17.4 x 15 MB = 261 MB/s at peak, against 87) and adds partial states
    Gave up   : scaling steps separately; a retry repeats all steps, about 2 s (A3)
    Revisit if: a step takes > 10 s or needs a GPU -> give that step its own queue

D3  Upload path
    Context   : 694 Mbit/s at burst peak, unreliable mobile networks (F1)
    Options   : (a) through the API  (b) signed multipart URLs + complete call + sweep
                (c) signed URLs + bucket events
    Chosen    : (b)
    Because   : keeps 87 MB/s off the API. The sweep covers lost complete calls without the
                extra event service that (c) needs (N5)
    Gave up   : up to about 15 min delay when the app dies before calling complete
    Revisit if: > 5% of uploads are found by the sweep -> add bucket events (c)

D4  EXIF stripping
    Context   : F3 says strip, but backup users may expect capture date and GPS back
    Options   : (a) strip, keep raw 30 days, then purge  (b) strip served copies, keep the
                original forever, private  (c) strip on the phone before upload
    Chosen    : (a)
    Because   : it is the literal reading of F3. taken_at is saved first so the timeline works,
                and 30 days (7.5 TB) leaves time to undo a stripping bug
    Gave up   : GPS and camera data, permanently, after 30 days
    Revisit if: users must restore exact originals -> (b), adding about 114 TB a year

D5  Virus scanning
    Context   : every file scanned before it can be viewed (F2)
    Options   : (a) ClamAV sidecar in each worker  (b) hosted scanning API
    Chosen    : (a)
    Because   : private photos stay inside our boundary, and 500,000 scans on a burst day (A1)
                carry no per-call fee
    Gave up   : memory for signatures in every worker; we own signature updates
    Revisit if: a compliance rule needs a certified scanner, or misses are reported -> (b)

D6  Push notifications
    Context   : push when processing finishes (F5); holiday uploads arrive in batches
    Options   : (a) one push per photo  (b) one push per user batch, 30 s quiet or 5 min max
    Chosen    : (b)
    Because   : with (a), a user uploading 300 photos gets 300 pushes. (b) still sends within
                45 s of the last photo (F5)
    Gave up   : up to 40 s of delay; a long upload gets a push every 5 min
    Revisit if: product needs per-photo updates -> show live progress in the app instead

D7  Compute and scaling
    Context   : demand moves from 2 to 12 workers (section 2), three engineers (N5)
    Options   : (a) serverless containers  (b) functions  (c) Kubernetes  (d) VMs
    Chosen    : (a)
    Because   : scores 41.5 against 37.0, 30.5, and 35.5 (section 9). A warm clamd suits a
                long-running container, not a short function
    Gave up   : some cost per vCPU compared with VMs, and minutes of scale-out time
    Revisit if: worker compute passes 30% of the monthly bill -> interruptible capacity or (d)

D8  Second copy of photos
    Context   : losing photos ends the product (N4)
    Options   : (a) one versioned bucket  (b) versioned + replica in a second account, cold tier
    Chosen    : (b)
    Because   : multi-zone storage does not protect against a bad purge job or stolen
                credentials; N4 asks for a 15 min RPO on account loss
    Gave up   : a second 119 TB a year, at cold-tier prices; slow, costly bulk restore
    Revisit if: the replica passes 25% of the bill -> replicate full photos, not thumbnails
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component       Copies    Zones  Failover            Tested          SPOF?  Fix or accepted risk
Load balancer   managed   3      provider            n/a             no
API             3         3      health checks       kill test       no
PostgreSQL      1+1       2      standby promotion   drill           no     minutes of downtime
Object storage  managed   3      provider            n/a             no     second account copy
Workers         2 to 12   2+     job retried         kill test       no
Scheduler       2+        2+     leases in database  kill test       no
APNs / FCM      external  -      rows wait           outage test     yes    accepted: push late
Region          1         -      restore elsewhere   not tested      yes    accepted by N2
Signing keys    1 set     -      rotation runbook    rotation drill  yes    accepted: two keys
On-call         3 people  -      rotation            -               no     runbooks
```

Upload path availability, with component figures assumed (verify against vendor SLAs): 0.9999 (balancer) x 1.0 (3 API copies) x 0.9995 (database) x 0.999 (storage) = 99.84%. That is above the 99.5% in N2 but would miss 99.9%.

```text
 # Component    Failure           Effect                  Detect             Mitigate
 1 Workers      burst beats       "processing" for        oldest job age     scale on backlog;
                scale-out         longer                  > 10 min           raise minimum to 6
                                                                             before holidays
 2 clamd        down or not       photos wait, none       scanner health     worker stops taking
                loaded            served unscanned        check              jobs; retries unspent
 3 Signatures   stale             new malware missed      age > 24 h         private mirror;
                                                                             keep last good set
 4 PostgreSQL   primary lost      API and jobs pause      health check       standby; app retries;
                                                                             signed uploads go on
 5 PostgreSQL   slow, bloated     claims slow down        claim p95, dead    archive done jobs,
                job table                                 tuples             tune autovacuum
 6 Worker       crash mid-job     job runs again          job expiry count   fixed keys, state
                                                                             check (D2)
 7 Decoder      hostile image     worker killed           out-of-memory      pixel cap, 5 attempts,
                                                          restarts           dead letter
 8 Strip step   bug damages       bad clean copy          decode check,      raw kept 30 days;
                files             stored                  canary             replay from raw
 9 APNs / FCM   slow or down      push late               send error rate    row stays; drop bad
                                                                             device tokens
10 Purge job    deletes too much  photos lost             daily count        only ready + 30 days;
                                                          against cap        cap; versioning
```

Residual risk: a region outage stops the service, though the second account still holds the photos.

Edge cases:

```text
#   Edge case                                 Handling                           Test
E1  First sync: one user sends 10,000 photos  low priority past 200 queued       two-user load test
E2  Same photo uploaded twice                 unique index returns existing      parallel create
E3  User deletes while the job runs           final update matches 0 rows;       delete mid-job
                                              worker removes its objects
E4  Photo rotated only through EXIF           rotate thumbnails; write minimal   8 orientation files
                                              orientation tag back after strip
E5  HEIC from iPhones                         libvips built with HEIC support    real device samples
E6  File too large for the scanner's limits   raise clamd limits above 200 MB;   201 MB, nested file
                                              "limit exceeded" is not "clean"
E7  Colors shift after the strip              keep the ICC color profile         wide-gamut sample
E8  EXIF date missing or nonsense             fall back to created_at            year 0000, 2099
E9  Crash after push, before the row updates  same collapse ID replaces it       kill at that line
```

## 8. SECURITY AND ABUSE

```text
 Threat                           Control
 Malicious image attacks decoder  workers in private subnet, no general internet access,
                                  non-root, read-only disk except temp, CPU and memory limits
 Unscanned file reaches a user    worker is the only writer to clean; CDN can read only clean
 Location leak                    metadata removed from photo and thumbnails; CI checks for GPS
 Reading another user's photo     user_id in every query; CDN URLs signed, 15 min
 Signed upload URL abused         one key, part sizes signed, 1 h expiry; worker checks sha256
 Storage abuse                    per-user quota and daily upload cap; 429
 Stolen credentials               workload identity; replica account denies deletes from primary
 Private data in logs             log photo ID and state only: no file names, GPS, or URLs
```

A user deletion must also reach raw objects, old versions, and the replica. Expire those within 30 days and say so in the privacy policy.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting: serverless containers in one region across three zones. The scores below are my judgment for this workload.

```text
Role: compute    weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate               Fit  Ops  Rel Cost Lock Team  Sum                       Total
Serverless containers     5    4    4    3    4    4  15 + 8 + 8 + 4.5 + 2 + 4   41.5  chosen
Functions per step        3    5    4    4    2    3  9 + 10 + 8 + 6 + 1 + 3     37.0
VMs in a scaling group    4    2    4    4    5    3  12 + 4 + 8 + 6 + 2.5 + 3   35.5
Kubernetes                4    1    4    3    4    2  12 + 2 + 8 + 4.5 + 2 + 2   30.5
Stops fitting when: worker compute passes 30% of the bill (D7)
```

```text
Role: job queue  weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate               Fit  Ops  Rel Cost Lock Team  Sum                        Total
pg-boss on PostgreSQL     5    4    3    5    5    5  15 + 8 + 6 + 7.5 + 2.5 + 5  44.0  chosen
Managed cloud queue       5    4    5    4    3    3  15 + 8 + 10 + 6 + 1.5 + 3   43.5
Kafka                     3    2    4    2    4    2  9 + 4 + 8 + 3 + 2 + 2       28.0
Stops fitting when: peak passes 200 jobs/s or queue work uses > 20% of database CPU (D1)
```

```text
 Component        AWS                   Azure                      Google Cloud
 API              ECS Fargate + ALB     Container Apps             Cloud Run
 Workers          ECS Fargate service   Container Apps             Cloud Run worker pools
 PostgreSQL       RDS Multi-AZ          Database for PostgreSQL    Cloud SQL (HA)
 Objects          S3                    Blob Storage               Cloud Storage
 CDN              CloudFront            Front Door                 Cloud CDN
 Secrets          Secrets Manager       Key Vault                  Secret Manager
```

Scaling rule: publish the queue depth every 30 s and set `workers = clamp(ceil(queued / 240), 2, 12)`. One worker clears 240 photos in 2 minutes. Scale in slowly, and let running jobs finish on shutdown.

Network: only the load balancer and CDN are public. Reach object storage through a private endpoint so photo traffic avoids NAT charges.

Data protection (3-2-1):

```text
Data class        Store          Backup                    Places        RPO     RTO     Tested
Ready photos      clean bucket   versioning + replica      2 accounts    15 min  hours   monthly
Photos in flight  raw bucket     phone still has the file  phone + raw   0       retry   replay
Rows and jobs     PostgreSQL     PITR + daily locked copy  2 accounts    5 min   1 h     quarterly
Thumbnails        clean bucket   rebuild from photo        n/a           n/a     days    sample
Code, infra       git            remote + IaC              2 remotes     0       2 h     rebuild
```

A point-in-time database restore can disagree with the buckets. After one, compare rows with objects and replay anything missing.

Cost drivers, largest first (price them in the vendor calculator): stored photos, the second copy, CDN egress when users restore, database, workers. Move full-size photos to an infrequent-access tier after 30 days, and check minimum-duration and retrieval fees first.

Verify before launch: container vCPU quota (12 x 4 = 48), scale-out time, replication time guarantees, and each service's SLA.

## 10. OPERATIONS

```text
 SLI/SLO : upload API success 99.5% per month (N2)
           uploaded -> ready: p95 < 60 s normal, < 15 min in burst (N3)
           batch done -> push accepted: p95 < 45 s (F5)
 Page    : oldest job > 15 min; dead letters > 20 in 10 min; no photo ready for 10 min while
           jobs wait; fast error-budget burn
 Ticket  : signatures > 24 h old; replication lag > 15 min; sweep finds > 5% of uploads
 Trace   : photo_id carried through API, job, and worker logs
 Deploy  : API rolling; workers canary 1 instance for 15 min; schema expand then contract
 Runbooks: scanner down, dead-letter replay, database failover, restore, bad strip release
```

Build order, with each step usable on its own:
1. Upload, state machine, sweep, and quotas.
2. Worker with scan, strip, and thumbnails, plus the hostile-file test set.
3. Push batching and the dead-letter replay command.
4. Replica, purge job, and a restore drill. Don't enable the purge until the restore has worked.
5. Load test: 17.4 photos/s for one hour, starting from 2 workers. Replace A3 and A4 with the measured values.

## 11. CODE SKELETON

TypeScript on Node.js. Check the pg-boss and sharp options against the versions you install.

```text
 src/api/      routes: create, complete, list, delete
 src/worker/   process-photo.ts, flush-push.ts, sweep.ts, purge-raw.ts
 src/ports/    store.ts, scanner.ts, exif.ts, push.ts   (interfaces; adapters beside them)
 src/db/       migrations, queries
```

```ts
// api/complete.ts: also called by the sweep, so both paths are identical (D3)
export async function completeUpload(userId: string, id: string) {
  const photo = await db.getPhoto(id, userId);               // ownership check
  if (!photo) throw new NotFound();
  if (photo.state !== "pending") return photo.state;         // repeat call is harmless
  await rawStore.finishMultipart(id);                        // treats "already done" as success
  const head = await rawStore.head(id);
  if (!head) throw new Conflict("object missing");
  if (head.bytes !== photo.bytes) throw new Unprocessable("size mismatch");

  return db.tx(async (tx) => {
    const moved = await tx.query(
      `UPDATE photos SET state='uploaded' WHERE id=$1 AND state='pending'`, [id]);
    if (moved.rowCount === 1) {
      const busy = (await tx.countQueued(userId)) > 200;     // E1: big syncs yield to others
      await boss.send("photo.uploaded", { v: 1, photoId: id }, {
        priority: busy ? 0 : 10,
        retryLimit: 5, retryDelay: 30, retryBackoff: true, expireInSeconds: 300,
        db: { executeSql: (sql, args) => tx.query(sql, args) },  // D1: same transaction
      });
    }
    return "uploaded";
  });
}

// worker/process-photo.ts: D2, safe to run twice
export async function processPhoto({ photoId }: { photoId: string }) {
  const photo = await db.getPhotoById(photoId);
  if (photo?.state !== "uploaded") return;                   // duplicate or deleted
  await withTempDir(async (dir) => {
    const raw = await rawStore.download(photoId, dir, { maxBytes: photo.bytes });
    if (!raw.sha256.equals(photo.sha256)) return finish(photo, "failed", "checksum");

    const scan = await scanner.scanFile(raw.path, { timeoutMs: 60_000 });  // throws if down
    if (scan === "infected") return finish(photo, "quarantined", "virus");
    if (scan !== "clean") return finish(photo, "failed", "unscannable");   // E6: fail closed

    const meta = await exif.read(raw.path);                  // D4: save the date first
    const clean = await exif.strip(raw.path, dir, { keep: ["ICC_Profile", "Orientation"] });
    const thumbs = await Promise.all([320, 1280].map((px) =>
      sharp(clean, { limitInputPixels: 200_000_000 })        // decompression bomb cap
        .rotate().resize(px, px, { fit: "inside", withoutEnlargement: true })
        .webp().toBuffer()));

    await cleanStore.putAll(photoId, clean, thumbs);         // same keys on each attempt
    const won = await finish(photo, "ready", null, meta);
    if (!won && (await db.stateOf(photoId)) === "deleted")   // E3
      await cleanStore.removeAll(photoId);
  });
}

async function finish(p: Photo, state: State, reason: string | null, meta?: Meta) {
  return db.tx(async (tx) => {
    const done = await tx.finishPhoto(p.id, state, reason, meta); // ... WHERE state='uploaded'
    if (done.rowCount !== 1) return false;                   // another attempt already won
    const ok = state === "ready" ? 1 : 0;
    await tx.query(                                          // D6: one row per user
      `INSERT INTO notify_pending (user_id, ready_n, problem_n, first_at, last_at)
       VALUES ($1, $2, $3, now(), now())
       ON CONFLICT (user_id) DO UPDATE SET
         ready_n = notify_pending.ready_n + excluded.ready_n,
         problem_n = notify_pending.problem_n + excluded.problem_n, last_at = now()`,
      [p.userId, ok, 1 - ok]);
    return true;
  });
}
```

The dead-letter handler calls `finish(photo, "failed", "retries")`, so the user is told and the raw file stays available for replay.

## 12. EVOLUTION

- **10x growth (500,000 a day as normal, 174/s burst peak):** worker cost and database load show up first. Expect about 120 workers at that peak, a connection pooler, and a move of the queue to a managed service (D1). The worker logic stays the same.
- **Storage:** at about 119 TB a year, tiering and plan quotas matter more to cost than any compute tuning.
- **Video:** add a separate queue and worker pool. Long transcodes would block photos (D2).
- **Splitting services:** not useful at three engineers. Reconsider when separate teams need to release separately.

Questions for you:
1. **Must users be able to restore the exact original, including GPS and camera data?** I assumed no and purge raw files after 30 days (D4). A yes adds about 114 TB a year per copy. Settle this before launch, because purged metadata cannot be recovered.
2. **Which cloud do you run on?** I assumed any of the three; only the section 9 mapping changes.
3. **Is one push per batch acceptable instead of one per photo?** I assumed yes (D6).

The skill's calculator and lint scripts were not permitted to run here, so the arithmetic and layout were done by hand.
