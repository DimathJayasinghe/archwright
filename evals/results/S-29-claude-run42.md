<!-- scenario: S-29 | agent: claude | variant: skill | run: 42
     date: 2026-12-26 | exit: 0 | seconds: 176 | skill: 6cb5adf
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 42, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 175.5, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:44:33Z", "variant": "skill"} -->

# Photo backup backend: archwright design

Mode: greenfield. Depth: standard. Scale tier: small in requests, large in bytes.
Platform: not stated, so the design is neutral, with AWS, Azure, and Google Cloud mapped in section 9.
All numbers are your inputs, labeled assumptions, or arithmetic from them.

SUMMARY
- The event rate is low (0.58 photos/s average, 17.4/s at holiday peak). The byte volume is not (about 114 TB in year one).
- Shape: phones upload straight to object storage. A Node.js worker pool, fed by a job queue inside your existing PostgreSQL, scans, strips, and makes thumbnails.
- The decisions that matter most are the queue in PostgreSQL instead of a broker (D1), and what happens to the original file when EXIF is stripped (D4). **D4 needs your answer before launch.**

Follows: C4 container view, valet key (D3), queue-based load leveling and competing consumers (D1), idempotent consumer (D2), asynchronous request-reply, RFC 9457 errors, SLOs.

```text
Constraint N1 (by request): event-driven backend
Simpler alternative       : process each photo inside the upload request
Justified when            : work is slow or bursty; here 2.5 s per photo (A3) and a 10x burst
Cost here                 : a "queued" state users can see, duplicate handling, a dead-letter queue
Fit at stated scale       : yes for a job queue; no for Kafka (17.4 events/s at peak)
```

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                            Target or measure
 F1  func   upload photos, resume after failure    a retry never creates a duplicate
 F2  func   virus scan every photo                 nothing unscanned is ever served
 F3  func   strip EXIF from every photo            no GPS or device data in served files
 F4  func   thumbnails for every photo             2 sizes: 256 px and 1024 px
 F5  func   push when processing finishes          every photo covered by one push
 N1  constr event-driven backend (by request)      slow work runs outside the request
 N2  perf   time from upload to ready              p95 < 60 s normally, < 30 min in burst
 N3  avail  upload API                             99.5% per month (about 3.6 h budget)
 N4  durab  acknowledged photos are never lost     RPO 0 for a zone loss
 N5  constr three engineers, Node.js, PostgreSQL   no new stateful system without a trigger
```

Non-goals: video, albums and sharing, face or text search, multi-region serving.

Assumptions:
- A1: "10x burst" means 500,000 photos/day, on about 10 days a year.
- A2: the busiest hours run at 3x the daily average.
- A3: one photo takes about 2.5 s end to end in a worker. **Measure this first; it sizes the fleet.**
- A4: a worker has 2 vCPU and 4 GB, and handles 2 photos at once.
- A5: the two thumbnails add about 5% to the photo's size.
- A6: each upload brings about 20 browse requests; one API instance serves 300 requests/s.
- A7: new workers take about 5 minutes to be running after a burst starts.

## 2. NAPKIN MATH

```text
 average     : 50,000 / 86,400 = 0.58 photos/s
 burst day   : 500,000 / 86,400 = 5.8 photos/s
 burst peak  : 5.8 x 3 (A2)                     = 17.4 photos/s
               -> tiny for a queue; PostgreSQL can hold it (D1)
 bandwidth   : 17.4 x 5 MB                      = 87 MB/s, about 700 Mbit/s at peak
               -> keep photo bytes out of the Node.js API (D3)
 workers     : normal peak 0.58 x 3 x 2.5 s     = 4.4 slots  -> 3 workers (6 slots)
               burst peak 17.4 x 2.5 s          = 43.5 slots -> 30 workers (60 slots, 24/s)
               -> autoscale from 3 to 30
 burst lag   : 17.4 x 300 s (A7)                = 5,220 photos waiting when scaling finishes
               5,220 / 6.6 = 791 s to drain (spare rate 24 - 17.4), about 13 min
               -> 5 + 13 = 18 min, inside the 30 min in N2
 photos/year : 50,000 x 365 + 450,000 x 10      = 22.75M
 storage     : 22.75M x 5 MB                    = 114 TB stripped masters in year one
               + 5% thumbnails (A5)             = 6 TB
               + second copy (D7)               = 114 TB
               -> about 234 TB; storage is the main cost, not compute
 database    : 22.75M rows x 1 KB               = 23 GB/year
               17.4 x about 10 writes per photo = 174 writes/s at peak
               -> one PostgreSQL primary is enough
 API         : 17.4 x (2 + 20) (A6)             = 383 requests/s at peak
               ceil(383 / (300 x 0.7)) + 1      = 3 instances
```

## 3. ARCHITECTURE

One codebase and one container image, started as three process types: `api`, `worker`, and `jobs`.

```text
 Mobile app
    │                                    │
    │ 1 POST /uploads (sync)             │ 2 PUT photo bytes (sync, presigned URL)
    │ 3 POST /uploads/{id}/complete      │
    ▼                                    ▼
 ┌─ Load balancer                     ┌─ Object storage: QUARANTINE bucket
 │  managed, TLS                      │  private, never served to anyone
 └─                                   └─
    │                                    ▲
    ▼                                    │ 5 GET original (sync)
 ┌─ api x3 (Node.js, stateless)          │
 │  auth, quota, presigned URLs          │
 └─                                      │
    │ 4 state + job, one transaction     │
    ▼                                    │
 ┌─ PostgreSQL (primary + standby)       │
 │  photos, push_batches, job queue      │
 └─                                      │
    ▲              ▲                     │
    │              │ claim job (poll)    │
    │              │                  ┌─ worker x3 to x30 (Node.js)
    │              └──────────────────│  scan -> strip EXIF -> thumbnails
    │                                 │  clamd (ClamAV) runs as a sidecar
    │                                 └─
    │                                    │ 6 PUT stripped master + thumbnails (sync)
    │                                    ▼
    │                                 ┌─ Object storage: LIBRARY bucket
    │                                 │  read through CDN with signed URLs
    │                                 └─
    │                                    │ async replication, masters only (D7)
    │                                    ▼
    │                                 ┌─ Second copy: other region and account
    │                                 └─
    │ 7 poll every 15 s
 ┌─ jobs x2 (Node.js)
 │  push sweeper, upload reconciler   ──── 8 send push (sync) ────▶ FCM / APNs
 └─
```

```text
 #   From -> To          Style  Protocol   Timeout  Retry         Idempotent by    On failure
 C1  App -> api          sync   HTTPS      10 s     client        user + sha256    retry later
 C2  App -> quarantine   sync   HTTPS PUT  5 min    client        same object key  new URL
 C3  api -> PostgreSQL   sync   SQL pool   2 s      none          transaction      503
 C4  api -> quarantine   sync   HTTPS HEAD 2 s      1x            read only        503
 C5  worker -> queue     async  SQL poll   2 s      next poll     photo id         lease ends
 C6  worker -> storage   sync   HTTPS      20 s     by the job    fixed keys       job retry
 C7  worker -> clamd     sync   local TCP  30 s     by the job    read only        fail closed
 C8  jobs -> FCM/APNs    sync   HTTPS      5 s      5x, backoff   push batch id    retry, alert
 C9  library -> copy     async  provider   -        provider      object version   lag alert
```

## 4. DATA MODEL AND API

```text
 photos(id PK, user_id, sha256, bytes, mime, state, taken_at, width, height,
        reject_reason, push_batch_id, created_at, finished_at)
   UNIQUE (user_id, sha256) WHERE state IN ('uploading','queued','ready','failed')
   INDEX  (user_id, taken_at DESC, id) WHERE state = 'ready'          timeline
   INDEX  (user_id, finished_at) WHERE push_batch_id IS NULL          push sweeper
   INDEX  (created_at) WHERE state = 'uploading'                      reconciler
 push_batches(id PK, user_id, ready_count, rejected_count, sent_at, attempts)
 devices(id PK, user_id, push_token UNIQUE, platform, last_seen_at)
 queue tables: owned by the queue library (D1)

 Object keys (fixed, so a repeated job overwrites the same objects)
   quarantine: {user_id}/{photo_id}/original
   library   : {user_id}/{photo_id}/master, .../t256.webp, .../t1024.webp
```

```text
 POST /uploads {sha256, bytes, mime}   -> 201 {photo_id, put_url} | 200 if already stored
 POST /uploads/{id}/complete           -> 202 {state: "queued"}   | 409 object missing
 GET  /photos?cursor=                  -> 200 timeline with signed CDN URLs
 GET  /photos/changes?since=           -> 200 state changes, called when the app opens
 DELETE /photos/{id}                   -> 204
 errors: RFC 9457 problem details; 429 with Retry-After; 413 over 100 MB; 402 over quota
```

Consistency: photo state is strongly consistent, because state and job share one database. The push is only a hint; `/photos/changes` is the truth.

```text
POST /uploads/{id}/complete                                      F1, decisions D1 and D3
Auth       : user token; the photo must belong to the user, else 404
Steps      : 1 HEAD the object                         -> 409 if missing or wrong size
             2 BEGIN
             3 UPDATE state uploading -> queued        -> if 0 rows, return current state
             4 insert the process-photo job in the same transaction
             5 COMMIT
Response   : 202; the app may now show "backed up, processing"
Retry safe : yes; the conditional update in step 3 enqueues only once
```

```text
Handler: process-photo (worker)                                  F2 to F4, decision D2
Steps      : 1 load photo; stop if state is not queued
             2 download original once; recompute sha256; check type by magic bytes
             3 scan with clamd                         -> infected: state rejected, stop
             4 read taken_at and dimensions into memory
             5 strip metadata without re-encoding; keep orientation and color profile
             6 make 2 thumbnails in a child process with memory and time limits
             7 PUT master and thumbnails to the library bucket
             8 UPDATE state queued -> ready, save taken_at, set finished_at
Timeout    : 120 s for the whole job; lease 5 min
Retries    : 5 with backoff and jitter, then dead-letter queue, state failed, alert
Priority   : a user's photos beyond 500 queued get low priority (E3)
```

Three EXIF traps are handled in steps 4 and 5:
- **Orientation:** removing the tag makes many phone photos appear sideways.
- **Capture date:** it lives in EXIF, so the timeline breaks unless you save it first.
- **Quality:** stripping by re-encoding degrades every photo, so remove the metadata segments instead.

## 5. REQUEST FLOWS

Upload and process:

```text
 App               API              Store              DB               Worker
  │─ POST /uploads ▶│                 │                 │                 │
  │                 │─ insert photo, state uploading ──▶│                 │
  │◀╌ id, PUT URL ╌╌│                 │                 │                 │
  │─ PUT bytes (5 MB, checksum) ─────▶│                 │                 │
  │─ POST complete ▶│                 │                 │                 │
  │                 │─ HEAD: size ok ▶│                 │                 │
  │                 │─ one tx: state queued + job row ─▶│                 │
  │◀╌ 202 queued ╌╌╌│                 │                 │                 │
  │                 │                 │                 │◀─ claim, lease ─│
  │                 │                 │◀─ GET original ───────────────────│
  │                 │                 │                 │                 │ scan, strip, thumbs
  │                 │                 │◀─ PUT stripped master, 2 thumbs ──│
  │                 │                 │                 │◀─ state ready ──│
```

Photo states:

```text
 uploading ── complete ──▶ queued ── pipeline ok ──▶ ready ── user deletes ──▶ deleted
     │                        │
     │                        ├── infected or not a photo ──▶ rejected
     │                        └── 5 attempts failed ──▶ failed ── replay ──▶ queued
     └── no object after 24 h ──▶ expired
```

Push (jobs process, every 15 s):
1. Find users with finished photos that have no push batch, where nothing is still queued or the oldest has waited 10 minutes.
2. In one transaction, create a `push_batches` row and stamp its ID on those photos.
3. Send one push ("248 photos backed up"), using the batch ID as the collapse key.
4. Set `sent_at`. Unsent batches are retried, so a crash between steps 2 and 4 loses nothing.

Reconciler (every 5 minutes): for photos in `uploading` for over 15 minutes, check whether the object exists. If it does, run the `complete` logic. This covers an app killed after its upload.

## 6. DECISIONS

```text
D1  Event backbone: job queue inside PostgreSQL
    Context   : carry one job per photo reliably with a small team (N1, N5)
    Options   : (a) PostgreSQL queue (pg-boss, SKIP LOCKED)  (b) managed queue plus outbox
                (c) Kafka
    Chosen    : (a)
    Because   : peak is 17.4 jobs/s; state and job commit in one transaction, so no outbox or
                relay is needed; N5 means no new system to learn or page for
    Gave up   : queue and data share one failure domain; job tables need vacuum attention
    Revisit if: jobs pass 500/s, or queue work exceeds 20% of database CPU -> (b)

D2  One job runs the whole pipeline
    Context   : scan, strip, and thumbnails are needed for every photo (F2, F3, F4)
    Options   : (a) one job with ordered steps  (b) one event and one consumer per step
    Chosen    : (a)
    Because   : scanning must come first anyway; (a) downloads 5 MB once, while (b) downloads it
                3 times (261 MB/s at peak instead of 87) and must join the results
    Gave up   : steps cannot scale separately; a late failure repeats the whole 2.5 s (A3)
    Revisit if: a step needs a GPU or takes over 10 s -> give that step its own queue

D3  Upload directly to object storage
    Context   : large uploads over poor mobile networks (F1)
    Options   : (a) stream through the Node.js API  (b) presigned URL (valet key)
    Chosen    : (b)
    Because   : (a) would push 87 MB/s through the API at peak; (b) leaves it 383 small requests/s
    Gave up   : the API never sees the bytes, so a complete call and a reconciler are needed
    Revisit if: median file size passes 100 MB (video) -> multipart presigned upload

D4  EXIF stripping: what happens to the original
    Context   : stripping is required (F3), but this is a backup app and it destroys user data
    Options   : (a) delete the original at once  (b) stripped master, original kept 30 days
                (c) keep both forever
    Chosen    : (b), with automatic deletion switched off until the owner confirms
    Because   : 30 days costs 50,000 x 30 x 5 MB = 7.5 TB and makes a stripping bug recoverable;
                (c) adds 114 TB a year; (a) cannot be undone
    Gave up   : after 30 days users cannot recover GPS or camera data
    Revisit if: the product promises exact originals -> (c), with only the stripped copy shared

D5  One push per batch, not per photo
    Context   : each photo needs a completion notice (F5)
    Options   : (a) one push per photo  (b) one push per user when their queue drains
    Chosen    : (b)
    Because   : a 300-photo holiday upload would send 300 pushes under (a), and users would turn
                notifications off; (b) still covers every photo exactly once (F5)
    Gave up   : up to 10 min delay during a long upload; a sweeper to run
    Revisit if: median batch size falls to 1 -> (a) is simpler

D6  Style and hosting: modular monolith, three process types, serverless containers
    Context   : three engineers build and operate everything (N5)
    Options   : (a) microservice per step on Kubernetes  (b) functions
                (c) one codebase on serverless containers
    Chosen    : (c)
    Because   : 3 to 30 workers is simple autoscaling; one repo and one pipeline suit 3 people;
                (b) reloads the large ClamAV signature set on every cold start
    Gave up   : process types share a release; at least 3 workers always run
    Revisit if: the team passes about 10 engineers, or deploys block each other weekly -> split

D7  Second copy of the masters
    Context   : losing photos ends a backup product (N4)
    Options   : (a) one region with versioning  (b) plus a cold copy in another region and account
    Chosen    : (b)
    Because   : (a) meets N4 for a zone, but not for a region loss or a compromised account;
                thumbnails (6 TB) are left out because they can be rebuilt
    Gave up   : a further 114 TB stored in year one, plus transfer charges
    Revisit if: the copy exceeds 30% of the total bill -> reconsider (a) with written acceptance

D8  Virus scanner: ClamAV beside each worker
    Context   : scan every photo before anything is served (F2)
    Options   : (a) ClamAV sidecar  (b) commercial scanning API  (c) cloud storage scanning service
    Chosen    : (a)
    Because   : no per-file fee on 22.75M photos a year, and photos stay in our network
    Gave up   : over 1 GB of memory per worker (measure it); we keep signatures fresh
    Revisit if: a customer or auditor requires a certified scanner -> (b) or (c)
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component         Copies    Zones  Failover            Tested          SPOF?  Fix or accepted risk
Load balancer     managed   3      provider            n/a             no
api               3         3      health checks       kill test       no
PostgreSQL        1+1       2      standby promotion   failover drill  no     brief 503s, app retries
Object storage    managed   3      provider            n/a             no
worker + clamd    3 to 30   3      lease expiry        kill test       no
jobs              2         2      SKIP LOCKED claims  kill test       no
FCM / APNs        external  -      none                outage test     yes    accepted: push is a hint
Region            1         -      restore from copy   restore drill   yes    accepted by N3 (99.5%)
Deploy pipeline   1         -      manual runbook      quarterly       yes    documented manual deploy
```

Upload path, assuming the balancer has 99.99%, PostgreSQL 99.95%, and storage 99.9% (verify each SLA): 0.9999 x 0.9995 x 0.999 = 99.84%, above the 99.5% in N3.

```text
 # Component       Failure           Effect                    Detect             Mitigate
 1 Worker          crash mid-job     photo delayed             lease expiry       job reruns; fixed keys
                                                                                  make it safe
 2 Worker pool     too slow in       ready time grows          oldest job age     autoscale; raise the
                   burst                                                          minimum before holidays
 3 clamd           down or stale     jobs stop (fail closed)   signature age      restart; alert at 24 h,
                   signatures                                  over 24 h          stop scanning at 48 h
 4 PostgreSQL      failover          uploads get 503, jobs     health check       app retries in the
                                     pause                                        background
 5 PostgreSQL      queue bloat       slow claims               dead rows, claim   short job retention,
                                                               latency            tuned autovacuum
 6 Object storage  slow or errors    jobs retry                error rate         backoff; pause claims if
                                                                                  over 50% fail
 7 FCM / APNs      down              late pushes               unsent batch age   retry; app syncs on open
 8 Strip step      bad output        damaged masters           sample decode      original kept 30 days
                                                               check              (D4); replay
```

```text
 Edge case                              Handling
 E1 same photo uploaded twice at once   unique index on user + sha256; both get the same photo
 E2 file overwritten after the scan     outputs come from the bytes scanned; quarantine not served
 E3 new user imports 20,000 photos      low priority above 500 queued, so others are not starved
 E4 decompression bomb                  pixel limit, child process with memory and time caps
 E5 HEIC from iPhones                   confirm your libvips build decodes it; test before launch
 E6 no capture date in EXIF             use the client file date, then the upload time
 E7 photo deleted while queued          conditional update finds no row; worker deletes its outputs
```

Residual risk: a photo clean today may match a signature published tomorrow. Old photos are not rescanned.

## 8. SECURITY AND ABUSE

```text
 Threat                           Control
 Malware reaches other users      two buckets; only worker output is served; scan fails closed
 Exploit in an image decoder      child process without credentials; non-root; egress allowlist
 Location leak                    EXIF stripped; GPS not stored in the database
 Reading another user's photos    owner check on every request; signed URLs that expire quickly
 Presigned URL abuse              one key, 15 min expiry, fixed size and checksum
 Storage abuse                    per-user quota and upload rate limit
 Stolen cloud credentials         workload identity; second copy in another account, delete-locked
 Hash probing                     no deduplication across users, so nobody learns who has a file
```

Data is encrypted in transit and at rest. Push text contains counts only, never file names or places.

## 9. DEPLOYMENT AND CLOUD MAPPING

One region, three zones, serverless containers. The scores below are my judgment for this workload.

```text
Role: event backbone   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
PostgreSQL queue              5    5    4    5    5    5    48.0  strong fit
Managed queue + outbox        4    4    5    4    3    3    40.5  strong fit
Self-run Redis queue          4    3    3    3    4    4    34.5  acceptable
Kafka                         2    1    4    2    4    2    23.0  poor fit

 PostgreSQL queue       = 5x3 + 5x2 + 4x2 + 5x1.5 + 5x0.5 + 5x1 = 48.0
 Managed queue + outbox = 4x3 + 4x2 + 5x2 + 4x1.5 + 3x0.5 + 3x1 = 40.5
 Self-run Redis queue   = 4x3 + 3x2 + 3x2 + 3x1.5 + 4x0.5 + 4x1 = 34.5
 Kafka                  = 2x3 + 1x2 + 4x2 + 2x1.5 + 4x0.5 + 2x1 = 23.0
 Stops fitting when: jobs pass 500/s or queue work passes 20% of database CPU (D1)
```

```text
Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Serverless containers         5    4    4    4    4    4    43.0  strong fit
Functions                     3    5    4    4    2    3    37.0  acceptable
VMs in a scaling group        4    2    4    4    5    3    35.5  acceptable

 Serverless containers  = 5x3 + 4x2 + 4x2 + 4x1.5 + 4x0.5 + 4x1 = 43.0
 Functions              = 3x3 + 5x2 + 4x2 + 4x1.5 + 2x0.5 + 3x1 = 37.0
 VMs in a scaling group = 4x3 + 2x2 + 4x2 + 4x1.5 + 5x0.5 + 3x1 = 35.5
 Stops fitting when: the worker fleet stays above 30 all day, every day
```

```text
 Component          AWS                    Azure                     Google Cloud
 api, worker, jobs  ECS on Fargate         Container Apps            Cloud Run (check support
                                                                     for polling workers)
 PostgreSQL         RDS for PostgreSQL     Database for PostgreSQL   Cloud SQL
 Object storage     S3                     Blob Storage              Cloud Storage
 CDN                CloudFront             Front Door                Cloud CDN
 Secrets and keys   Secrets Manager, KMS   Key Vault                 Secret Manager, Cloud KMS
 Edge protection    WAF                    WAF (Front Door)          Cloud Armor
 Push               FCM and APNs directly  same                      same
```

Workers and the database sit in private subnets. Reach object storage through a private endpoint, because sending 5 MB photos through a NAT gateway is an avoidable cost.

Data protection:

```text
Data class        Store        Backup                     Places          RPO     RTO   Tested
Photo masters     library      versioning + locked copy   3 zones + 2nd   0 zone, 0 zone, restore
                               in another account         region          1 h     1 day  drill
                                                                          region  region
Originals (30 d)  quarantine   versioning                 3 zones         0 zone  n/a   sample
Thumbnails        library      none; rebuilt from master  3 zones         n/a     days  rebuild
Metadata + queue  PostgreSQL   PITR + daily locked copy   2 zones + 2nd   5 min   1 h   restore
                                                          region                        drill
Config, infra     git          remote + IaC               2 remotes       0       2 h   rebuild
```

- **Zone loss:** RPO 0 in N4 requires a synchronous standby for PostgreSQL. The 5-minute figure is for restoring from backup.
- **User deletion:** the locked copy must expire deleted photos too, for example after 30 days, to honor erasure requests.

Cost drivers, largest first (use the provider's calculator):
1. Object storage: about 234 TB by the end of year one, and it grows every year.
2. CDN egress for browsing.
3. Cross-region replication transfer.
4. Workers. At 2 photos at a time, 50,000 x 2.5 s / 2 is about 17 busy worker-hours a day.
5. PostgreSQL.

The biggest saving is moving masters older than about 90 days to a cooler class, since browsing mostly reads thumbnails. Check retrieval fees and minimum storage periods first.

Verify against vendor docs: SLAs, replication lag, container vCPU quota (30 workers x 2 = 60 vCPU), presigned URL checksum support, and ClamAV stream size limits against the 100 MB cap.

## 10. OPERATIONS

```text
 SLI   : upload API success rate; time from queued to ready
 SLO   : 99.5% success per month (N3); p95 ready < 60 s, < 30 min on burst days (N2)
 Page  : oldest normal-priority job > 30 min; upload errors > 5% for 10 min; signatures > 24 h old
 Ticket: any dead-letter job; replication lag > 1 h; database disk > 70%; unsent push > 15 min
 Scale : workers = ceil(normal + low jobs waiting / 200) + 3, between 3 and 30
 Roll  : one worker first for 15 min, then all; schema changes expand, then contract
```

Runbooks to write: replay dead-letter jobs, restore a photo from the second copy, PostgreSQL failover, stale signatures, holiday preparation (raise minimum workers to 10 and check quotas).

Build order:
1. Upload, `complete`, and the timeline, with the reconciler.
2. The worker pipeline: scan, strip, thumbnails, dead-letter replay.
3. Push batching.
4. Second copy and a restore drill.
5. A load test at 17.4 photos/s that includes killing workers mid-job.

Launch gate: steps 1 to 5 pass, and D4 is confirmed.

## 11. CODE SKELETON

TypeScript on Node.js. `JobQueue` is a port, so moving to a managed queue later (D1) changes one adapter.

```text
 src/
   modules/uploads/   routes.ts  complete.ts  reconciler.ts
   modules/pipeline/  process-photo.ts  scanner.ts  strip.ts  thumbs.ts
   modules/push/      sweeper.ts  sender.ts
   ports/             queue.ts  object-store.ts  scanner.ts
   main-api.ts  main-worker.ts  main-jobs.ts        three process types (D6)
```

```ts
// ports/queue.ts: the pg-boss adapter implements this; check its transaction support by version
export interface JobQueue {
  send(tx: Tx, name: string, data: object, opts: { priority: number }): Promise<void>;
}

// modules/uploads/complete.ts
export async function completeUpload(userId: string, photoId: string, d: Deps) {
  const photo = await d.photos.findOwned(userId, photoId);
  if (!photo) throw notFound();
  if (photo.state !== "uploading") return photo.state;        // a retry is harmless

  const head = await d.quarantine.head(originalKey(photo), { timeoutMs: 2_000 });
  if (!head || head.bytes !== photo.bytes) throw conflict("object_missing_or_wrong_size");

  await d.db.tx(async (tx) => {
    const moved = await d.photos.transition(tx, photoId, "uploading", "queued");
    if (!moved) return;                                       // a parallel call won
    const waiting = await d.photos.countQueued(tx, userId);
    const priority = waiting > 500 ? 0 : 10;                  // E3: fairness
    await d.queue.send(tx, "process-photo", { photoId }, { priority });   // D1: same tx
  });
  return "queued";
}

// modules/pipeline/process-photo.ts: may run twice, so every step is repeatable (D2)
export async function processPhoto(photoId: string, d: Deps, signal: AbortSignal) {
  const photo = await d.photos.find(photoId);
  if (!photo || photo.state !== "queued") return;

  const dir = await d.tmp.create();
  try {
    const original = await d.quarantine.download(originalKey(photo), dir, { signal });
    if (original.sha256 !== photo.sha256 || !isAllowedImage(original.magicBytes)) {
      await d.photos.reject(photoId, "invalid_file");
      return;
    }
    const verdict = await d.scanner.scan(original.path, { timeoutMs: 30_000 });
    if (verdict === "infected") {                             // scanner errors throw: fail closed
      await d.photos.reject(photoId, "infected");
      return;
    }
    const meta = await readMeta(original.path);               // before stripping
    const master = await stripLossless(original.path, {       // no re-encoding
      keep: ["Orientation", "ICC_Profile"],
    });
    const thumbs = await renderInChild(original.path, [256, 1024], {
      timeoutMs: 30_000, maxPixels: 250_000_000,              // E4
    });

    await d.library.putAll(photo, { master, thumbs }, { signal });        // fixed keys
    const done = await d.photos.finish(photoId, {             // WHERE state = 'queued'
      takenAt: meta.takenAt, width: meta.width, height: meta.height,
    });
    if (!done && (await d.photos.isDeleted(photoId))) await d.library.deleteAll(photo);   // E7
  } finally {
    await d.tmp.remove(dir);
  }
}
```

```sql
CREATE TABLE photos (
  id            uuid PRIMARY KEY,
  user_id       uuid NOT NULL REFERENCES users(id),
  sha256        bytea NOT NULL,
  bytes         bigint NOT NULL CHECK (bytes BETWEEN 1 AND 104857600),
  mime          text NOT NULL,
  state         text NOT NULL CHECK (state IN
                ('uploading','queued','ready','rejected','failed','expired','deleted')),
  taken_at      timestamptz,
  width         int,
  height        int,
  reject_reason text,
  push_batch_id uuid REFERENCES push_batches(id),
  created_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz
);
CREATE UNIQUE INDEX photos_dedupe ON photos (user_id, sha256)
  WHERE state IN ('uploading','queued','ready','failed');

-- push sweeper: users who are due one push (D5); run in the batch-creating transaction
SELECT p.user_id
FROM photos p
WHERE p.push_batch_id IS NULL AND p.state IN ('ready','rejected')
GROUP BY p.user_id
HAVING min(p.finished_at) < now() - interval '10 minutes'
    OR NOT EXISTS (SELECT 1 FROM photos q
                   WHERE q.user_id = p.user_id AND q.state = 'queued');
-- then UPDATE photos SET push_batch_id = $1 WHERE id IN (SELECT id ... FOR UPDATE SKIP LOCKED)
```

## 12. EVOLUTION

At 10x (500,000 photos/day normally, 174/s at burst peak):
- **First limit:** the worker fleet, which would need about 435 busy slots, or roughly 300 workers. Speed up thumbnails and scanning before buying that.
- **Second limit:** storage cost, at over 1 PB a year. Cooler storage classes become essential.
- **PostgreSQL:** about 1,740 writes/s and 230M rows a year. Partition `photos` by user, and move the queue out if D1's trigger fires.

What not to add yet: Kafka, Kubernetes, microservices, or a Redis cache. Nothing in section 2 calls for them.

Questions for you:
1. **Must users be able to get their exact original back, GPS included?** I assumed no, with a 30-day safety window and deletion off until you confirm (D4). A yes adds about 114 TB in year one.
2. **Which cloud are you on?** I assumed none and kept the design neutral.
3. **Is one push per upload batch acceptable?** I assumed yes (D5).

Also ask your lawyer about duties to detect and report illegal images. They vary by country, and a virus scan does not cover them.

The skill's Python checkers needed an approval I did not have, so I checked the arithmetic, scores, and layout by hand; its lint script has not been run on this answer.
