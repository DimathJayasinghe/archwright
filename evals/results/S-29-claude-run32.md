<!-- scenario: S-29 | agent: claude | variant: skill | run: 32
     date: 2026-12-26 | exit: 0 | seconds: 184 | skill: 6cb5adf
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 32, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 183.9, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:40:22Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
Reference reading is done and I'm writing up the design now. The skill's Python calculators and lint script needed an approval I didn't have, so I did the arithmetic and format checks by hand.

# Photo backup pipeline: event-driven backend

Mode: greenfield. Depth: standard. Platform: not stated, so the design is neutral, with a three-cloud mapping in section 9.
Numbers marked A are assumptions. Vendor limits and prices must be verified against vendor docs.

SUMMARY
- Phones upload straight to object storage. A small Node.js API records each photo and its event in one PostgreSQL transaction, and a pool of workers does the rest.
- The burst is only about 17 photos/s. **PostgreSQL can be the event queue, so you don't need Kafka, microservices or Kubernetes.**
- The decisions that matter most are the queue (D1), one job per photo (D2), and what EXIF stripping does to a user's only backup (D5).

Follows: C4 container view, modular monolith, valet key (pre-signed URL), transactional outbox, competing consumers, queue-based load leveling, idempotent consumer, RFC 9457 errors, SLOs.

```text
Constraint N1 (by request): event-driven processing
Simpler alternative       : process each photo inside the upload request
Justified when            : work is slow, bursty, or can fail independently of the request
Cost here                 : "processing" states users can see, duplicate handling, queue monitoring
Fit at stated scale       : yes; about 3 s of work per photo (A3) and a 10x burst. An event
                            broker is not needed at 17.4 events/s (section 2)
```

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                             Target or measure
 F1  func   upload photos, resume after failure     no photo bytes pass through the API
 F2  func   thumbnails for every photo              3 sizes, correct orientation
 F3  func   virus scan every photo                  nothing is served before a clean verdict
 F4  func   strip EXIF from every photo             no GPS or device tags in any served file
 F5  func   push when processing finishes           every photo is covered by a push (D6)
 N1  constr event-driven (by request)               work starts from events, not in the request
 N2  speed  upload complete -> ready                p95 < 2 min normal, < 10 min in a burst
 N3  avail  API accepts uploads                     99.5% per month (budget about 3.6 h)
 N4  durab  a photo shown as "backed up" survives   no loss from one zone or one account failing
 N5  team   3 engineers, Node.js and PostgreSQL     no new stateful system to operate
```

Non-goals: video, face or object search, albums and sharing, photo editing, multi-region serving.

Assumptions:
- A1: the peak hour runs at 3x the daily average, on burst days too.
- A2: 10 burst days a year.
- A3: one photo takes about 3 s in one worker slot (1 vCPU). **Load test this first, because it sets the fleet size.**
- A4: three thumbnails total about 0.2 MB.
- A5: a user session uploads about 20 photos.
- A6: a worker has 2 vCPU, 8 GB and 2 slots. The virus signatures take a large share of that memory.

## 2. NAPKIN MATH

```text
 average   : 50,000 / 86,400                      = 0.58 photos/s
 burst     : 500,000 / 86,400                     = 5.8 photos/s
 burst peak: 5.8 x 3 (A1)                         = 17.4 photos/s
             -> small for PostgreSQL; a streaming log has no trigger here
 upload    : 17.4 x 5 MB = 87 MB/s                = about 700 Mbit/s
             -> keep bytes off the API (D3)
 slots     : 17.4 x 3 s (A3)                      = 52 busy slots at burst peak
             0.58 x 3 (A1) x 3 s                  = 5.2 busy slots at normal peak
             -> CPU is the bottleneck, and it varies 10x, so autoscale (D7)
 ceiling   : 30 workers x 2 slots = 60 slots / 3 s = 20 photos/s, 87% busy at burst peak
 scale lag : floor of 2 workers = 4 slots = 1.33 photos/s
             (17.4 - 1.33) x 300 s to scale up    = about 4,800 photos queued
             4,800 / 20                           = 240 s wait -> inside 10 min (N2)
 DB writes : 17.4 x about 8 per photo             = about 140 writes/s
 DB conns  : 30 workers x 3 + 4 API x 10          = 130 -> set the limit to 200
 photos/yr : 355 x 50,000 + 10 x 500,000 (A2)     = 22.75M
 storage/yr: 22.75M x 5.2 MB (A4)                 = about 118 TB, plus a second copy (D8)
             -> storage grows without limit and will dominate the bill
 pushes    : 500,000 / 20 (A5)                    = 25,000 per burst day if grouped (D6)
```

## 3. ARCHITECTURE

```text
 Phone app
   │ 1 POST /uploads, 3 POST /complete (sync)         │ 2 PUT photo bytes (sync, signed URL)
   ▼                                                  ▼
 ┃ API (Node.js, 2-4 copies)                        ┃ QUARANTINE BUCKET
 ┃ auth, signed URLs, status                        ┃ private, never served
   │                                                  │
   │ 3 one transaction: photo state + event           │ 5 download original
   ▼                                                  ▼
 ┃ POSTGRESQL (primary + standby)   4 claim job     ┃ WORKERS (Node.js, 2-30 copies)
 ┃ photos, devices                 ───────────────▶ ┃ verify hash -> virus scan -> strip EXIF
 ┃ jobs (outbox and queue)         ◀─────────────── ┃ -> thumbnails
                                    7 ready + event ┃ ClamAV runs beside each worker
                                                      │                    │
                                 6 write clean files  │                    │ 8 grouped push
                                                      ▼                    ▼
 Phone app ◀── signed URLs ── CDN ◀── origin ── ┃ CLEAN BUCKET     ┃ FCM / APNs ──▶ phone
                                                ┃ photo + 3 thumbs
                                                  │ 9 replicate (async)
                                                  ▼
                                                ┃ BACKUP BUCKET (separate account)
```

The API and workers are one codebase and one deployable image, started as two process types.

Communication map:

```text
#   From -> To             Style  Timeout  Retry             Idempotent by     On failure
C1  Phone -> API           sync   10 s     client, backoff   user + sha256     app retries
C2  Phone -> quarantine    sync   1 h URL  client            same object key   ask for a new URL
C3  API -> PostgreSQL      sync   2 s      none              transaction       503
C4  PostgreSQL -> worker   async  5 min    5 attempts        photo state       job marked dead
                                  lease
C5  Worker -> ClamAV       sync   30 s     by the job        read only         fail closed
C6  Worker -> buckets      sync   30 s     by the job        fixed keys        job retried
C7  Worker -> FCM / APNs   sync   5 s      by the job        collapse id       job retried
C8  Clean -> backup        async  -        provider          object version    replication alert
```

## 4. DATA MODEL AND API

```text
 photos  id uuidv7 PK, user_id, sha256, bytes, content_type, status, taken_at, width, height,
         reject_reason, created_at, ready_at, notified_at
         UNIQUE (user_id, sha256) WHERE status <> 'deleted'      dedupe
         INDEX  (user_id, taken_at DESC, id)                     gallery, keyset pages
 jobs    id PK, kind, photo_id, user_id, dedupe_key, run_at, attempts, dead, last_error
 devices user_id, push_token, platform
 Object key: u/{user_id}/{photo_id}/{full|t1|t2|t3}   thumbnails need no table
```

Events and their consumers. Each event is a row in `jobs`:

```text
 Event            Written when                     Job            Effect
 photo.uploaded   the upload is confirmed          process_photo  scan, strip, thumbnails
 photo.finished   photo is ready, rejected, failed notify_user    one push per user per 60 s
 photo.deleted    the user deletes a photo         purge_photo    delete objects after 1 h
```

Endpoints:

```text
 POST   /uploads               up to 100 {sha256, bytes, type} -> [{photo_id, status, put_url?}]
 POST   /photos/{id}/complete  -> 202 {status: processing}
 GET    /photos?cursor=        -> gallery page with signed CDN URLs, ready photos only
 GET    /photos/status?ids=    -> state per photo (the app must not depend on push arriving)
 DELETE /photos/{id}           -> 202
 Errors: problem details (RFC 9457); 429 with Retry-After
```

```text
POST /photos/{id}/complete                                      F1, N1, D1
Auth       : user token; photo must belong to the user, else 404
Steps      : 1 HEAD the quarantine object; missing or wrong size -> 409 upload_incomplete
             2 BEGIN
             3 UPDATE photos SET status='processing' WHERE status='awaiting'
             4 if one row changed, insert the process_photo job
             5 COMMIT
Retry safe : yes; a second call changes no row and returns the current status
Budget     : p95 < 300 ms
```

```text
Handler: process_photo                                          F2, F3, F4, D2
Steps      : 1 skip if the photo is no longer 'processing'
             2 download to local disk; check sha256 and the real file type
             3 scan with ClamAV; infected -> rejected, stop
             4 read taken_at, then strip metadata; keep orientation and color profile
             5 make 3 thumbnails with the rotation applied
             6 write 4 objects to the clean bucket
             7 one transaction: status='ready', add notify_user job, delete this job
Retries    : 5 attempts, exponential backoff with jitter, then dead + photo 'failed' + alert
Time limit : 2 min per attempt, below the 5 min lease
```

Consistency: photo state is strongly consistent. Push and the backup copy are eventually consistent.

## 5. REQUEST FLOWS

Upload and processing:

```text
 Phone             API            PostgreSQL       Quarantine        Worker         Clean
   │─ POST /uploads ▶│                │                │                │             │
   │                 │─ insert rows ─▶│                │                │             │
   │◀╌ signed URLs ╌╌│                │                │                │             │
   │────────────── PUT bytes ────────────────────────▶│                │             │
   │─ POST complete ▶│                │                │                │             │
   │                 │─ state + job ─▶│                │                │             │
   │◀╌ 202 ╌╌╌╌╌╌╌╌╌╌│                │◀──────────── claim job ────────│             │
   │                 │                │                │◀── download ───│             │
   │                 │                │                │                │ scan, strip │
   │                 │                │                │                │ thumbnails  │
   │                 │                │                │                │── 4 PUTs ──▶│
   │                 │                │◀─── ready + notify_user job ───│             │
   │◀╌╌╌╌╌╌╌╌╌╌╌╌ push: "20 photos backed up" (up to 60 s later) ╌╌╌╌╌│             │
```

Photo lifecycle:

```text
 awaiting ──complete──▶ processing ──clean──────▶ ready ──delete──▶ deleted
    │                       ├──infected or not an image──▶ rejected
    │ no object, 24 h       └──5 attempts used──▶ failed ──replay──▶ processing
    ▼
 row removed
```

**The app may offer "free up space" only for `ready` photos**, never when the upload merely finishes.

A sweeper runs every 5 minutes. If a photo has been `awaiting` for 10 minutes and its object exists, the sweeper completes it. This covers phones that die between steps 2 and 3.

## 6. DECISIONS

```text
D1  Event queue
    Context   : durable events with retries and delays for 3 engineers (N1, N5)
    Options   : (a) jobs table in PostgreSQL, claimed with SKIP LOCKED  (b) managed queue plus
                an outbox relay  (c) managed Kafka plus an outbox relay
    Chosen    : (a)
    Because   : the burst peak is 17.4 jobs/s and about 140 writes/s; the state change and the
                event commit together, so there is no dual write and no relay to run (N5)
    Gave up   : isolation (a database outage also stops the queue), replay of old events, and
                some vacuum tuning on a high-churn table
    Revisit if: sustained load passes 500 jobs/s in a load test, or a second team needs the
                same events -> use (b) behind the same JobQueue interface

D2  One job per photo, not one queue per step
    Context   : scan, strip, and thumbnails all need the same bytes (F2, F3, F4)
    Options   : (a) a queue and service per step  (b) one job that runs all steps in order
    Chosen    : (b)
    Because   : (a) downloads 5 MB three times, 261 MB/s instead of 87 MB/s at peak, and adds
                states between steps; all steps together take only about 3 s (A3)
    Gave up   : scaling steps separately; a late failure repeats up to 3 s of work
    Revisit if: any one step exceeds 30 s, or needs different hardware -> split out that step

D3  Upload path
    Context   : 87 MB/s of photo bytes at burst peak (F1)
    Options   : (a) stream through the API  (b) pre-signed URLs straight to object storage
    Chosen    : (b)
    Because   : it removes about 700 Mbit/s from the API, so 2-4 small copies are enough
    Gave up   : inspecting bytes before they land; needs quarantine (D4) and the sweeper
    Revisit if: more than 2% of uploads fail on mobile networks -> add multipart uploads

D4  Virus scanning
    Context   : untrusted files must never be served (F3)
    Options   : (a) ClamAV beside each worker  (b) the cloud provider's bucket scanning
                (c) a third-party scanning API
    Chosen    : (a)
    Because   : it is platform neutral, has no per-file fee on 22.75M photos/yr, and keeps
                private photos in your account
    Gave up   : memory in every worker (A6), slower starts, and daily signature updates
    Revisit if: the platform offers (b) for less than the memory cost of (a) -> use (b)

D5  What EXIF stripping keeps
    Context   : F4 says strip, but this is a backup and capture date drives the gallery
    Options   : (a) strip by re-encoding the image  (b) strip metadata only, keep pixels as they
                are, save taken_at in PostgreSQL  (c) as (b), plus an encrypted private original
    Chosen    : (b)
    Because   : it meets F4 for every stored file with no quality loss; (c) would add about
                114 TB/yr per copy and keep the GPS data you asked to remove
    Gave up   : restored photos lose GPS and camera data for good, and their hash differs
                from the file on the phone
    Revisit if: users expect exact originals back, or GPS features are planned -> use (c)

D6  Push notifications
    Context   : a push when processing finishes (F5)
    Options   : (a) one push per photo  (b) one push per user per 60 s, with a photo count
    Chosen    : (b)
    Because   : A5 means 20 buzzes per session with (a); (b) cuts 500,000 burst-day pushes to
                about 25,000 and still covers every photo
    Gave up   : up to 60 s of delay on the push
    Revisit if: per-photo pushes are a firm requirement -> set the window to 0

D7  Worker hosting
    Context   : 5 busy slots at normal peak, 52 at burst peak (section 2)
    Options   : (a) serverless containers  (b) a function per event  (c) VMs in a scaling group
    Chosen    : (a)
    Because   : 43.0 against 37.0 and 33.5 in section 9; large virus signatures make cold
                functions slow, and N5 rules out patching VMs
    Gave up   : scaling to zero; at least 2 workers always run
    Revisit if: average use of the 2-worker floor stays under 10% for a month -> test (b)

D8  Second copy of the photos
    Context   : the photos are the product, and phones delete their copy (N4)
    Options   : (a) one multi-zone bucket with versioning  (b) plus replication to a cold-tier
                bucket in a separate account
    Chosen    : (b)
    Because   : (a) does not survive a compromised account or a bad cleanup script (N4)
    Gave up   : paying for another 118 TB per year of cold storage, plus replication requests
    Revisit if: the second copy exceeds 25% of the storage bill -> keep thumbnails out of it
```

## 7. FAILURE MODES

SPOF pass:

```text
Component       Copies    Zones  Failover            Tested          SPOF?  Fix or accepted risk
Load balancer   managed   2+     provider            n/a             no
API             2-4       2      health checks       kill test       no
PostgreSQL      1+1       2      standby promotion   drill (gate)    no     uploads pause briefly
Workers         2-30      2      lease expires       kill test       no
Object storage  managed   3      provider            n/a             no     backup copy (D8)
FCM / APNs      1 each    -      job retries         block in test   yes    accepted: app polls
Region          1         -      restore elsewhere   not tested      yes    accepted by N3
On-call         3 people  -      rota                -               no     runbooks
```

Availability with assumed component figures: 0.9999 x 0.999999 (two API copies) x 0.9995 x 0.999 = 99.84%, above N3.

```text
 # Component     Failure          Effect                   Detect              Mitigate
 1 PostgreSQL    primary down     no new uploads or jobs;  health check,       standby; app retries;
                                  started PUTs continue    5xx rate            sweeper completes
 2 Workers       crash mid-photo  photo delayed up to      attempts > 1 rate   lease expires, another
                                  5 min                                        worker takes over
 3 Workers       backlog in       "processing" for longer  oldest job age      autoscale; raise floor
                 a burst                                                       before holidays
 4 ClamAV        down or stale    no photos become ready,  signature age,      fail closed; worker
                                  or new threats missed    ping check          stops claiming jobs
 5 Bad photo     crashes decoder  one photo fails          dead job count      5 attempts, then dead;
                                                                               replay tool
 6 Bad deploy    broken output    corrupt thumbnails or    canary photo set    10% canary; roll back;
                 (wrong data)     GPS tags left in         checked per deploy  reprocess from
                                                                               quarantine (7 days)
 7 Object store  slow             jobs time out            store p95 latency   30 s timeouts; pause
                                                                               claiming, then resume
 8 FCM / APNs    down             late or missing pushes   push error rate     retries; app polls
```

Residual risk: a full region outage stops the service, though stored photos survive in the backup copy.

```text
#   Edge case                                 Handling                           Test
E1  Two workers process the same photo        Fixed keys; only the current       Expire a lease
                                              lease holder can commit            mid-job
E2  Same photo uploaded twice                 Unique user + sha256; the API      Parallel upload
                                              returns the existing photo
E3  URL reused to swap the file after a scan  Clean files come from the scanned  Overwrite during
                                              local copy, not from quarantine    processing
E4  User deletes a photo during processing    The ready update matches no row;   Delete mid-job
                                              purge runs 1 h later
E5  One user imports 40,000 photos            Past 200 in flight, that user's    Bulk import while
                                              jobs are spaced 0.5 s apart        others upload
E6  Orientation lost with the EXIF            Keep that tag; rotate thumbnails   8 orientations
E7  HEIC photos from iPhones                  Image library built with HEIC      Real iPhone files
                                              support; stock sharp may lack it
E8  Decompression bomb                        Pixel, memory, and time limits     Crafted image
E9  Processing fails after all retries        Quarantine copy kept; push says    Force 5 failures
                                              "needs attention"
```

E5 means a 40,000-photo import takes about 5.5 hours, so N2 excludes photos past a user's first 200.

## 8. SECURITY AND ABUSE

```text
 Threat                          Control
 Malware or decoder exploit      non-root, read-only workers; no outbound access except the stores,
                                 database, push, and signature mirror; patched libraries
 Reading another user's photos   owner check on every request; short-lived signed CDN URLs
 Location leaks                  EXIF stripped (F4); output re-read to confirm; no GPS in logs
 Oversized or fake uploads       size and checksum signed into the URL; type checked from the bytes
 Storage abuse                   per-user quota and rate limits; 429 with Retry-After
 Stolen credentials              workload identity; secrets manager; separate backup account
 Data exposure                   TLS; encryption at rest; public bucket access blocked
```

Account deletion must also reach the backup bucket. Expire deleted objects there after 30 days.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting: one region, two or more zones, serverless containers. Keep your current provider if it has these pieces.

```text
Role: event queue      weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                        Fit  Ops  Rel Cost Lock Team   Total  Rating
Jobs table in PostgreSQL           5    4    4    5    5    5    46.0  strong fit
Managed queue + outbox relay       4    4    5    4    3    3    40.5  strong fit
Managed Kafka + outbox relay       3    2    4    1    4    2    26.5  poor fit
Top: Jobs table in PostgreSQL = 5x3 + 4x2 + 4x2 + 5x1.5 + 5x0.5 + 5x1 = 46.0
Stops fitting when: sustained load passes 500 jobs/s

Role: worker compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                        Fit  Ops  Rel Cost Lock Team   Total  Rating
Serverless containers              5    4    4    4    4    4    43.0  strong fit
Functions per event                3    5    4    4    2    3    37.0  acceptable
VMs in a scaling group             4    2    3    4    5    3    33.5  acceptable
Top: Serverless containers = 5x3 + 4x2 + 4x2 + 4x1.5 + 4x0.5 + 4x1 = 43.0
Stops fitting when: the always-on floor costs more than the work it does (D7)
```

```text
 Component      AWS                     Azure                     Google Cloud
 API, workers   ECS on Fargate          Container Apps            Cloud Run (check always-on
                                                                  worker support)
 PostgreSQL     RDS                     Database for PostgreSQL   Cloud SQL
 Buckets        S3                      Blob Storage              Cloud Storage
 CDN            CloudFront              Front Door                Cloud CDN
 Secrets        Secrets Manager         Key Vault                 Secret Manager
 Monitoring     CloudWatch              Azure Monitor             Cloud Monitoring
```

Data protection:

```text
Data class       Store             Backup                 Places               RPO    RTO  Tested
Photo metadata   PostgreSQL        daily + PITR 7 days    primary, standby,    5 min  1 h  restore
                                                          backup account                   drill
Ready photos     clean bucket      versioning +           3 zones + backup     0 zone 4 h  sample
                                   replication (D8)       account              1 h acct    restore
Unprocessed      quarantine        none; kept until       3 zones              0 zone n/a  sweeper
                                   ready + 7 days                                          test
Config, infra    version control   infrastructure code    2 remotes            0      2 h  rebuild
```

After a database restore, list the clean bucket to rebuild any missing photo rows. For this to work, store the user, hash and `taken_at` in each object's metadata.

Cost drivers, largest first: stored photos and their second copy, CDN egress on restores, worker CPU hours, then the database. Move full-size photos to a cooler tier after about 30 days and keep thumbnails hot. Use private storage endpoints so photo traffic avoids NAT charges.

Verify before launch: container quota for 30 workers, scanner file-size limit, database connection limit, push provider rate limits.

## 10. OPERATIONS

```text
 SLI   : time from complete to ready; share of upload API calls that succeed
 SLO   : p95 < 2 min normal, < 10 min burst (N2); 99.5% success per month (N3)
 Page  : oldest runnable process_photo job > 10 min; upload errors > 5% for 10 min;
         workers unable to scan
 Ticket: any dead job; signatures older than 48 h; replication lag > 1 h; jobs table bloat
 Scale : workers on runnable jobs per slot plus oldest job age; raise the floor to 15 workers
         the day before a known holiday
 Roll  : one worker as canary with a fixed photo set; expand-and-contract migrations
 Runbook hooks : replay dead jobs, scanner outage, database failover, reprocess a date range
```

Load test before launch: 20 photos/s for one hour with real iPhone and Android files. This confirms or corrects A3.

Build order:
1. Upload, `complete`, sweeper and the jobs table.
2. Worker with scan, strip and thumbnails.
3. Push, delete and per-user pacing.
4. Backup replication, restore drill and burst load test.

## 11. CODE SKELETON

TypeScript on Node.js. Layout: `src/{api,worker,photos,jobs,notify,adapters}`.

```sql
CREATE TABLE jobs (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind       text NOT NULL,
  photo_id   uuid,
  user_id    uuid NOT NULL,
  dedupe_key text,
  run_at     timestamptz NOT NULL DEFAULT now(),   -- also the lease: claiming moves it forward
  attempts   int NOT NULL DEFAULT 0,
  dead       boolean NOT NULL DEFAULT false,
  last_error text
);
CREATE INDEX jobs_ready ON jobs (kind, run_at) WHERE NOT dead;
-- D6: at most one unclaimed notify job per user
CREATE UNIQUE INDEX jobs_dedupe ON jobs (dedupe_key) WHERE attempts = 0 AND NOT dead;
```

```ts
// jobs/queue.ts: D1. Replaceable by a managed queue behind the same functions.
export async function claim(db: Pool, kind: string, limit: number): Promise<Job[]> {
  const { rows } = await db.query(
    `WITH next AS MATERIALIZED (
       SELECT id FROM jobs WHERE kind = $1 AND NOT dead AND run_at <= now()
       ORDER BY run_at LIMIT $2 FOR UPDATE SKIP LOCKED)
     UPDATE jobs j SET attempts = attempts + 1, run_at = now() + interval '5 minutes'
     FROM next WHERE j.id = next.id RETURNING j.*`, [kind, limit]);
  return rows;
}

// E1: attempts acts as a fencing token; a worker whose lease was taken over cannot commit.
export async function finish(tx: PoolClient, job: Job): Promise<void> {
  const r = await tx.query(
    `DELETE FROM jobs WHERE id = $1 AND attempts = $2`, [job.id, job.attempts]);
  if (r.rowCount === 0) throw new LeaseLost(job.id);     // rolls back the whole transaction
}

// worker/processPhoto.ts: D2, one job runs every step
export async function processPhoto(job: Job, d: Deps, signal: AbortSignal): Promise<void> {
  if (job.attempts > 5) return d.bury(job);              // catches photos that crash the worker
  const photo = await d.photos.get(job.photo_id);
  if (photo?.status !== 'processing') return d.tx(tx => finish(tx, job));   // E4

  const file = await d.quarantine.download(photo, { signal });              // removed in finally
  try {
    const bad = (await sha256(file)) !== photo.sha256 ? 'hash_mismatch'
      : !(await isSupportedImage(file)) ? 'not_an_image'                    // checks real bytes
      : (await d.scanner.scan(file, { signal })).infected ? 'infected'      // D4: throws if down
      : null;
    if (bad) return await complete(job, d, 'rejected', { reject_reason: bad });

    const meta = await d.images.readMeta(file);                             // before stripping
    const clean = await d.images.stripMetadata(file, { keep: ['Orientation', 'ICC_Profile'] });
    const thumbs = await d.images.thumbnails(file, [256, 1024, 2048], { signal });   // E6
    await d.clean.putAll(photo, clean, thumbs, { signal });                 // fixed keys: E1
    await complete(job, d, 'ready', { taken_at: meta.takenAt });
  } finally {
    await d.removeTemp(file);
  }
}

// State change, next event, and job removal commit together (outbox, D1)
async function complete(job: Job, d: Deps, status: 'ready' | 'rejected', fields: Fields) {
  await d.tx(async tx => {
    const changed = await d.photos.transition(tx, job.photo_id, 'processing', status, fields);
    if (changed) await tx.query(
      `INSERT INTO jobs (kind, user_id, dedupe_key, run_at)
       VALUES ('notify_user', $1, 'notify:' || $1::text, now() + interval '60 seconds')
       ON CONFLICT (dedupe_key) WHERE attempts = 0 AND NOT dead DO NOTHING`, [job.user_id]);
    await finish(tx, job);
  });
}
```

Omitted: the polling loop, `d.bury` (marks the job dead, sets the photo to `failed`, queues the push), and the error path. The error path sets `run_at` to a jittered backoff and records `last_error`. `notify_user` selects finished photos with `notified_at IS NULL`, sends one push with a collapse id, then marks them. A crash in between can repeat a push but never lose one.

If you would rather not own the queue code, pg-boss is an established Node.js library for the same pattern.

## 12. EVOLUTION

- **At 10x (500,000/day, burst peak about 174/s):** worker CPU grows to about 520 busy slots and storage passes 1 PB a year. The jobs table should still cope, but load test it. Add a connection pooler, and renegotiate storage pricing first.
- **More event consumers** (search, albums, face grouping): insert one job row per consumer. Move to a managed queue or pub/sub when a second team owns a consumer (D1).
- **Video:** give it a separate job kind and worker pool, because it breaks the 2-minute limit.

Open questions, with the defaults I used:
1. Should users get their exact original back, including GPS and camera data? Default: no, only the stripped photo is kept (D5). **Settle this before launch, because stripped data can't be recovered** once the 7-day quarantine copy is deleted.
2. Is one grouped push per user per minute acceptable, or must every photo trigger its own? Default: grouped (D6).
3. Which cloud do you run on today? Default: neutral, using the section 9 mapping.
