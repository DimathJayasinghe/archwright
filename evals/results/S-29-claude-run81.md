<!-- scenario: S-29 | agent: claude | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 156 | skill: 062b458
     prompt: Design the backend for a photo backup app where users upload about 50,000 photos a day, 5 MB each
on average, with a 10x burst after holidays. For every photo we need thumbnails, virus scanning,
EXIF stripping, and a push notification when processing finishes. The team has three engineers
and already runs Node.js and PostgreSQL. Design the event-driven backend. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1f2143e6550cabe426e40ebb9df11504896cd5651373b360626ea70b943335a9", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-29", "scenario_file_sha256": "5a3e190e4110bf75f50a1cf8a9275351d75936b52e2c0973382aaf2f9c7ce12f", "seconds": 155.5, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:14:32Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
# Photo backup processing: archwright design

Mode: greenfield. Depth: standard. Scale tier: small on average, spiky after holidays.
Platform: not named, so the design is cloud-neutral, with AWS, Azure and Google Cloud mapping in section 9.
All numbers are your inputs, labeled assumptions, or computed from them.

SUMMARY
- **Shape:** phones upload straight to object storage. Each stored photo raises an event into one managed queue, and one Node.js worker scans, strips and thumbnails it. PostgreSQL holds the state.
- **Load:** a normal day is 0.6 photos/s and the burst peak is about 17/s. That needs a queue and autoscaling workers, not Kafka, microservices or Kubernetes.
- **Confirm two choices:** what happens to the un-stripped original (D4), and grouped pushes instead of one per photo (D5).

Follows: C4 container view, decision records, Twelve-Factor processes, valey key (pre-signed URL, D1), queue-based load leveling and competing consumers (D2), idempotent consumer (D3), transactional outbox (D5), RFC 9457 errors, SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                               Target or measure
 F1  func   upload photos from a phone                resumes after app kill or lost network
 F2  func   virus-scan every photo                    nothing served before a clean result
 F3  func   strip EXIF from every photo               no GPS or device data in served files
 F4  func   thumbnails for every photo                3 sizes
 F5  func   push when processing finishes             within 60 s of the last photo in a batch,
                                                      or every 5 min during a long upload
 N1  speed  upload finished -> ready                  p95 < 5 min normally, < 30 min in a burst
 N2  avail  accept uploads                            99.5% per month (3.6 h); phones retry
 N3  durab  a photo shown as "backed up" is not lost  RPO 0 for one zone failing
 N4  team   three engineers, Node.js + PostgreSQL     no cluster or broker to operate
```

Non-goals: video, Live Photo clips, sharing, albums, search, face recognition, multi-region.

Assumptions:
- A1: 50,000 photos/day at 5 MB (given). A burst day is 10x (given), about 10 such days a year.
- A2: the busiest hour runs at 3x that day's average.
- A3: one photo costs about 3 vCPU-seconds to scan, strip and resize. **Measure this first**, because the fleet size depends on it.
- A4: workers have 2 vCPU, process 2 photos at once, and are planned at 70% utilization.
- A5: three thumbnails total about 0.3 MB; database rows and indexes take about 1 KB per photo.
- A6: maximum file size is 100 MB; formats are JPEG, PNG, WebP and HEIC.
- A7: a typical upload session is 20 photos.

## 2. NAPKIN MATH

```text
 normal rate  : 50,000 / 86,400                    = 0.58 photos/s; x3 (A2) = 1.74/s peak
 burst rate   : 500,000 / 86,400                   = 5.8 photos/s; x3 (A2) = 17.4/s peak
                -> any managed queue handles this; no need for a streaming platform
 burst ingest : 17.4 x 5 MB                        = 87 MB/s, about 0.7 Gbit/s
                -> do not pass photo bytes through Node.js (D1)
 one worker   : 2 vCPU / 3 s x 0.7 (A3, A4)        = 0.467 photos/s
 fleet normal : ceil(1.74 / 0.467)                 = 4 workers at peak; minimum 2
 fleet burst  : 30 workers x 0.467                 = 14 photos/s
 burst backlog: (17.4 - 14) x 3,600 s              = about 12,200 photos after the peak hour
 burst wait   : 12,200 / 14                        = about 870 s, or 15 min
                -> a cap of 30 workers meets N1, with about 15 min left for scale-up lag
 photos/year  : 50,000 x 365 + 450,000 x 10 days   = 22.75M
 full-size    : 22.75M x 5 MB                      = about 114 TB added per year
 thumbnails   : 22.75M x 0.3 MB                    = about 6.8 TB per year
 raw holding  : 50,000 x 5 MB x 30 days (D4)       = 7.5 TB, plus 2.25 TB per burst day
 database     : 22.75M x 1 KB                      = about 23 GB per year
                -> one PostgreSQL primary is enough for years
 pushes       : 50,000 / 20 (A7)                   = 2,500/day grouped, instead of 50,000
```

Compute follows the burst and shrinks afterwards. **Storage never shrinks, so it becomes the main long-term cost.**

## 3. ARCHITECTURE

```text
 Phone app
 │  1 POST /photos (sync)          2 PUT photo bytes (sync, pre-signed URL)
 │                                 │
 ▼                                 ▼
 ┌─ API (Node.js, 2+ copies)       ┌─ RAW bucket (private, never served)
 │  auth, limits, signed URLs      │  untouched uploads, treated as hostile
 └─ │                              └─ │
    │ SQL (sync)                      │ 3 "object created" event (async)
    ▼                                 ▼
 ┌─ PostgreSQL (primary+standby)   ┌─ Photo queue ──── after 5 tries ──▶ Dead-letter queue
 │  photos, push_batches (outbox)  └─ │
 └─ ▲       │                         │ 4 one message = one photo (async)
    │       │                         ▼
    │       │                      ┌─ Photo worker (Node.js, 2 to 30 copies)
    │       │                      │  scan -> strip EXIF -> thumbnails
    │       │                      └─ │            │
    │       │      6 commit (sync)    │            │ 5 write results (sync)
    └───────│─────────────────────────┘            ▼
            │                                   ┌─ CLEAN bucket (private)
            │ 7 poll due batches (every 5 s)    │  stripped full-size + thumbnails
            ▼                                   └─ read by phone through signed URLs
 ┌─ Scheduler (Node.js, 2 copies)
 │  push sender, sweeper, purge    ──── 8 push (async) ────▶ FCM / APNs ──▶ Phone
 └─
```

This is one repository and one container image with three entry points: `api`, `worker` and `scheduler`.

```text
 From -> To              Style  Carries               If it fails
 Phone -> API            sync   metadata, SHA-256     phone retries; hash makes it safe
 Phone -> RAW            sync   photo bytes           phone asks for a new URL and retries
 RAW -> queue            async  object key, version   sweeper finds the photo and re-queues it
 Queue -> worker         async  one photo             redelivered; dead-letter after 5 tries
 Worker -> PostgreSQL    sync   status + push batch   message is not acknowledged; retried
 Scheduler -> FCM/APNs   async  batch summary         batch stays open and is retried
```

## 4. DATA MODEL AND API

```sql
CREATE TABLE photos (
  id           uuid PRIMARY KEY,
  user_id      uuid NOT NULL REFERENCES users(id),
  sha256       bytea NOT NULL,             -- hash of the original upload
  bytes        bigint NOT NULL,
  status       text NOT NULL CHECK (status IN ('awaiting_upload','processing','ready',
                 'infected','unsupported','failed','expired','deleting')),
  taken_at     timestamptz,                -- copied from EXIF before stripping
  taken_offset text,                       -- null when the camera did not record it
  width        int,
  height       int,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX photos_dedupe ON photos (user_id, sha256)
  WHERE status IN ('awaiting_upload','processing','ready');
CREATE INDEX photos_timeline ON photos (user_id, taken_at DESC, id) WHERE status = 'ready';
CREATE INDEX photos_stuck ON photos (updated_at)
  WHERE status IN ('awaiting_upload','processing','deleting');

CREATE TABLE push_batches (                -- the outbox (D5)
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      uuid NOT NULL REFERENCES users(id),
  ready_count  int NOT NULL DEFAULT 0,
  bad_count    int NOT NULL DEFAULT 0,
  opened_at    timestamptz NOT NULL DEFAULT now(),
  last_at      timestamptz NOT NULL DEFAULT now(),
  state        text NOT NULL DEFAULT 'open',   -- open, sending, sent, dropped
  lease_until  timestamptz,
  attempts     int NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX push_one_open ON push_batches (user_id) WHERE state = 'open';
```

```text
 POST   /photos       [{sha256, bytes, type}], up to 100  -> 200 [{id, status, uploadUrl?}]
                      same hash returns the same photo; 429 + Retry-After over the limit
 GET    /photos       ?cursor=                            -> ready photos + signed thumbnail URLs
 GET    /photos/{id}                                      -> status, signed full-size URL
 DELETE /photos/{id}                                      -> 202, purged in the background
 Object keys: raw/{userId}/{photoId}   clean/{userId}/{photoId}/{full|t256|t1024|t2048}
```

Status is strongly consistent because it is read from the primary.

**Client rule:** show "backed up", or offer to free phone space, only when the status is `ready`. An upload that has finished but not been processed is not a backup yet.

## 5. REQUEST FLOWS

Upload and processing:

```text
 Phone           API         RAW bucket      Queue         Worker      PostgreSQL
   │─ POST ──────▶│               │             │             │             │
   │              │─ insert awaiting_upload ───────────────────────────────▶│
   │◀╌ URLs ╌╌╌╌╌╌│               │             │             │             │
   │─ PUT bytes ─────────────────▶│             │             │             │
   │◀╌ 200 ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│─ event ────▶│             │             │
   │              │               │             │─ message ──▶│             │
   │              │               │             │             │─ claim ────▶│
   │              │               │◀─ get exact version ──────│             │
   │              │               │             │             │ scan, strip,│
   │              │               │             │             │ thumbnails, │
   │              │               │             │             │ write CLEAN │
   │              │               │             │             │─ ready + ──▶│
   │              │               │             │             │  push batch │
   │              │               │             │◀─ ack ──────│             │
```

Push: every 5 seconds the scheduler claims batches that are due, sends one push per batch, then marks it sent. A batch is due after 30 s without a new photo, or 5 minutes after it opened.

Photo lifecycle:

```text
 awaiting_upload ──▶ processing ──┬──▶ ready ──▶ deleting ──▶ (row removed)
        │                         ├──▶ infected      raw kept 30 days, never served
        │ no upload in 24 h       ├──▶ unsupported   corrupt file or unknown format
        ▼                         └──▶ failed        5 tries used; engineer can replay
     expired
```

## 6. DECISIONS

```text
D1  Upload path
    Context   : 5 MB files, 10x burst, unreliable mobile networks (F1, A1)
    Options   : (a) upload through the Node.js API  (b) pre-signed URL to object storage
    Chosen    : (b)
    Because   : the burst peak is 87 MB/s (section 2); (b) keeps all of it off the API
    Gave up   : inspection before the file is stored, so RAW must be treated as hostile
    Revisit if: over 2% of uploads fail on large files -> add multipart resumable upload

D2  Event transport
    Context   : 17.4 events/s at peak and nobody to operate a broker (N4)
    Options   : (a) PostgreSQL job table  (b) managed queue fed by storage events  (c) Kafka
    Chosen    : (b)
    Because   : the event fires even if the phone kills the app after uploading (F1), and it
                waits safely while PostgreSQL is down; (c) has no trigger at 17.4/s
    Gave up   : one more service, and no single transaction across queue and database
    Revisit if: 3+ independent consumers need every event, or replay is required
                -> add a pub/sub topic, then consider a stream

D3  One worker per photo, or one service per step
    Context   : scan, strip and resize all need the same bytes (F2, F3, F4)
    Options   : (a) three services joined by events  (b) one worker, three steps in order
    Chosen    : (b)
    Because   : the scan must finish first (F2), so little can run in parallel; (a) downloads
                each photo 3 times, 261 MB/s instead of 87 MB/s at peak, and needs a join step
    Gave up   : scaling steps separately; a failure in one step repeats the whole photo (3 s)
    Revisit if: one step passes 70% of processing time or needs a GPU -> split out that step

D4  What happens to the original with its EXIF
    Context   : F3 says strip every photo, but a backup user may expect the exact original
    Options   : (a) delete the original at once  (b) keep it 30 days, then delete
                (c) keep it forever, private, and serve only stripped copies
    Chosen    : (b)
    Because   : it follows F3 literally with a 30-day window to fix mistakes; (c) stores a
                second full copy, about 114 TB more per year (section 2)
    Gave up   : after 30 days GPS and camera data are gone for good; the date taken survives
    Revisit if: you promise users "original quality with all data" -> (c), before the first
                photos reach 30 days old

D5  Push notifications
    Context   : a push when processing finishes, for every photo (F5)
    Options   : (a) one push per photo  (b) one push per user batch, via an outbox table
    Chosen    : (b)
    Because   : A7 means (a) sends 20 pushes per session, and a 500-photo upload sends 500;
                the batch row commits with the status, so no finished photo is missed
    Gave up   : up to 30 s of extra delay (5 min during a long upload)
    Revisit if: product wants one push per photo -> set the batch window to zero

D6  Where the code runs
    Context   : load swings from 2 to 30 workers; three engineers (N4)
    Options   : (a) functions  (b) serverless containers  (c) virtual machines
    Chosen    : (b)
    Because   : the scanner keeps a large signature database in memory, which is slow to load
                on function cold starts; (b) scores 41.5 against 37.0 for (a) (section 9)
    Gave up   : scale-to-zero; two workers always run
    Revisit if: a managed scanning service replaces the in-worker scanner -> reconsider (a)

D7  Second copy of the clean photos
    Context   : replication across zones does not protect against deletion or a stolen key (N3)
    Options   : (a) versioning only  (b) versioning plus a cold copy in a separate account
    Chosen    : (b)
    Because   : backup is the product, and one bad script could otherwise erase 114 TB a year
    Gave up   : cold storage and transfer cost for every full-size photo
    Revisit if: the copy exceeds 25% of the storage bill -> review tier and retention
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component        Copies     Zones  Failover            Tested          SPOF?  Fix or accepted risk
Load balancer    managed    3      provider            n/a             no
API              2+         2      health checks       kill test       no
PostgreSQL       1+1        2      standby promotion   failover drill  no     uploads pause briefly
Object storage   managed    3      provider            n/a             no
Photo queue      managed    3      provider            n/a             no
Workers          2 to 30    2      message redelivery  kill test       no
Scheduler        2          2      row leases          kill test       no
FCM / APNs       external   -      batch is retried    outage test     yes    accepted: push is late
Virus signatures 1 source   -      last good copy      stale test      yes    alert 24 h, stop 72 h
Region           1          -      none                -               yes    accepted (N2)
On-call          3 people   -      rotation            drill           no     runbooks in repo
```

Upload path: 99.99% balancer x 99.9999% API pair x 99.95% database x 99.9% storage = about 99.84%. That passes N2 but would miss a 99.9% target. The inputs are placeholders, so check the published SLAs.

```text
 # Component     Failure            Effect                  Detect            Mitigate
 1 Storage event lost or late       photo never processed   sweeper count     sweeper checks rows
                                                                              over 1 h old, requeues
 2 Worker        killed mid-photo   photo delayed 5 min     message age       redelivery; same output
                                                                              keys, so safe to repeat
 3 PostgreSQL    failover or down   no new uploads;         health check      workers stop polling so
                                    queue grows                               retries are not used up
 4 Scanner       down or stale      no photo becomes ready  signature age     fail closed: queue
                                                                              waits, nothing skipped
 5 Bad photo     crashes decoder    one photo retried       dead-letter > 0   5 tries, then "failed"
                                                                              and push says so
 6 Burst         above plan         longer wait             oldest message    raise the worker cap;
                                                            age > 15 min      uploads still accepted
 7 Push provider slow or down       push is late            unsent batch age  5 s timeout, backoff;
                                                                              app also shows status
 8 Bad deploy    strips wrongly     damaged clean copies    canary checks     reprocess from RAW
                                                                              within 30 days (D4)
```

Residual risk: a regional outage stops the service, and a stripping bug found after 30 days cannot be repaired.

```text
 #   Edge case                                  Handling                         Test
 E1  Same event delivered twice                 conditional status update;       send it twice
                                                second commit changes 0 rows
 E2  Clean file scanned, then swapped using     worker reads one exact version;  reuse the URL
     the same upload URL                        RAW is never served
 E3  Tiny file that expands to huge pixels      cap at 250 megapixels, memory    bomb fixtures
                                                and time limits
 E4  First backup of 20,000 photos by one user  max 300 unfinished per user,     load test with
     delays everyone else                       then 429 + Retry-After           one heavy user
 E5  Photo turns sideways after stripping       keep orientation and color       golden images
                                                profile, drop everything else
 E6  HEIC cannot be decoded                     build image library with HEIC;   real phone files
                                                prove it in CI
 E7  User deletes while it is processing        commit changes 0 rows; purge     delete mid-job
                                                runs 1 h later and removes all
 E8  EXIF has no date, or a time without zone   null date or null offset; sort   fixtures
                                                falls back to created_at
```

## 8. SECURITY AND ABUSE

```text
 Threat                        Control
 Malware stored and shared     scan first, fail closed; only CLEAN objects get download URLs (F2)
 Exploit in an image parser    worker has no public internet, read-only disk, non-root user,
                               access only to its buckets, queue and database role
 Reading another user's photo  ownership check on every ID; private buckets; 10 min signed URLs
 Upload URL misuse             URL fixes key, size and checksum, and expires in 15 min
 Location data leaking         strip, then re-read the output and fail if GPS remains (F3);
                               never log EXIF; RAW readable by the worker role only
 Free storage abuse            per-user quota, 300 unfinished uploads, request rate limits
 Stolen credentials            workload identity, no stored cloud keys, backup in other account
```

A virus scan does not detect illegal imagery. Get legal advice on your reporting duties before adding any sharing feature.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting: serverless containers in one region and at least two zones. Scale workers on queue backlog per worker plus oldest message age, with a minimum of 2 and a maximum of 30. Before known holidays, raise the minimum to 10.

```text
Role: event transport   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Managed queue                 5    5    5    5    3    3    47.0  strong fit (chosen)
PostgreSQL job table          4    4    3    5    5    5    41.0  strong fit
Managed Kafka                 3    2    4    2    4    2    28.0  poor fit
Top: Managed queue = 5x3 + 5x2 + 5x2 + 5x1.5 + 3x0.5 + 3x1 = 47.0

Role: compute           weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Serverless containers         5    4    4    3    4    4    41.5  strong fit (chosen)
Functions                     3    5    4    4    2    3    37.0  acceptable
Virtual machines              4    2    3    5    5    3    35.0  acceptable
Top: Serverless containers = 5x3 + 4x2 + 4x2 + 3x1.5 + 4x0.5 + 4x1 = 41.5
```

The scores are my judgment for this workload. If you cannot add a managed queue, the PostgreSQL table is a sound second choice.

```text
 Component         AWS                       Azure                      Google Cloud
 API, workers      ECS Fargate + ALB         Container Apps             Cloud Run
 PostgreSQL        RDS for PostgreSQL        Database for PostgreSQL    Cloud SQL
 Buckets           S3                        Blob Storage               Cloud Storage
 Storage event     S3 event notifications    Event Grid                 Pub/Sub notifications
 Queue + DLQ       SQS                       Service Bus                Pub/Sub
 Secrets, identity Secrets Manager, IAM      Key Vault, managed ID      Secret Manager, IAM
 Metrics, alerts   CloudWatch                Azure Monitor              Cloud Monitoring
```

Network: only the load balancer is public. Workers reach object storage through a private endpoint, which avoids paying NAT charges on every photo. A scheduled job mirrors virus signatures into a bucket so workers need no internet access.

```text
Data class       Store        Backup                  Places             RPO       RTO   Tested
Clean photos     CLEAN        versioning + cold copy  3 zones + other    0 zone,   24 h  monthly
                                                      account            1 h acct        sample
Thumbnails       CLEAN        none; rebuild           3 zones            n/a       days  rebuild
Raw uploads      RAW          none; 30 days only      3 zones            0 zone    n/a   replay
Database         PostgreSQL   standby, point-in-time  2 zones + other    0 zone,   1 h   quarterly
                              + daily export          account            5 min           restore
Code and infra   version      remote + infrastructure 2 remotes          0         4 h   rebuild
                 control      as code
```

RPO 0 for the database requires a synchronous standby. The RTO values are targets until a drill proves them. User deletions must also clear the cold copy, old versions and backups within a stated period, such as 35 days.

Cost drivers, largest first:
1. Full-size storage, growing about 114 TB per year.
2. The cold copy.
3. Download traffic, which you have not sized yet.
4. Worker vCPU hours.
5. The database.

The queue should be minor. Move full-size photos to an infrequent-access tier after 30 to 60 days, once you have checked retrieval fees and minimum storage periods.

Verify against vendor docs: prices and SLAs, queue retention and maximum visibility timeout, container vCPU quota (this needs 60 plus headroom), scanner memory use, and push provider limits.

## 10. OPERATIONS

```text
 SLI/SLO : upload finished -> ready: 95% under 5 min normally, under 30 min on burst days (N1)
           POST /photos success: 99.5% per month (N2)
           batch due -> push accepted by provider: 95% under 60 s (F5)
 Page    : oldest message > 15 min normally, > 30 min on burst days
           API error budget: 2% burned in 1 h; signatures > 72 h old
 Ticket  : any dead-letter message; signatures > 24 h; sweeper re-queues above 0.1% of uploads
 Track   : seconds per photo by step, workers running, infected rate, storage growth
 Trace   : photoId in every log line across API, queue, worker and push
 Rollout : canary one worker, compare failure rate and golden images, then roll the rest
           schema changes expand first, contract later; freeze risky deploys before holidays
 Runbooks: queue backlog, dead-letter replay, database failover, stale signatures, false positive
```

Prove these before launch:
1. Load test 17.4 photos/s for one hour with real phone files.
2. Kill workers mid-photo and check that nothing is lost or counted twice.
3. Fail over the database during uploads.
4. Restore the database and a sample of photos from the other account.
5. Upload the EICAR test file and confirm it is never downloadable.

Build order: upload plus status, then scan and strip, then thumbnails, then push. Do not open to users until scanning and the sweeper both work.

## 11. CODE SKELETON

TypeScript on Node.js. `// Dn` marks the decision each line implements.

```text
 src/
   photos/     domain rules, ports, processPhoto
   push/       batching and sender
   adapters/   postgres, objectStore, queue, clamav, exiftool, sharp, fcm
   main/       api.ts  worker.ts  scheduler.ts
```

```ts
// photos/ports.ts
type Outcome = 'ready' | 'infected' | 'unsupported' | 'failed';
interface UploadEvent { photoId: string; userId: string; key: string; version: string }

interface ObjectStore {
  download(key: string, version: string, toFile: string): Promise<{ sha256: string }>;
  putClean(key: string, file: string): Promise<void>;
  markRawDone(key: string, version: string): Promise<void>;   // tag starts 30-day expiry (D4)
}
interface Scanner { scan(file: string): Promise<'clean' | 'infected'> }   // throws if stale

// photos/processPhoto.ts: safe to run any number of times (D3, E1)
export async function processPhoto(e: UploadEvent, d: Deps): Promise<void> {
  const photo = await d.photos.claim(e.photoId);
  if (!photo) return;                                         // deleted or expired
  if (photo.status === 'ready') return d.store.markRawDone(e.key, e.version);
  if (photo.status !== 'processing') return;                  // already infected or failed

  await d.withTempDir(async (dir) => {
    const raw = `${dir}/raw`;
    const { sha256 } = await d.store.download(e.key, e.version, raw);        // E2
    if (sha256 !== photo.sha256) return d.photos.finish(photo, 'failed');

    if (await d.scanner.scan(raw) === 'infected')             // F2: before any decoding
      return d.photos.finish(photo, 'infected');

    const info = await d.images.probe(raw, { maxPixels: 250_000_000 });      // E3
    if (!info.ok) return d.photos.finish(photo, 'unsupported');

    const full = await d.images.stripMetadata(raw, dir);      // keeps orientation, color (E5)
    await d.images.assertNoPrivateMetadata(full);             // F3: throws, so it is retried
    const thumbs = await d.images.thumbnails(full, [256, 1024, 2048]);

    const base = `clean/${photo.userId}/${photo.id}`;         // same keys on every retry
    await d.store.putClean(`${base}/full`, full);
    for (const t of thumbs) await d.store.putClean(`${base}/t${t.size}`, t.file);

    await d.photos.finish(photo, 'ready', info);
    await d.store.markRawDone(e.key, e.version);
  });
}

// adapters/postgres.ts: status and push batch commit together (D5)
async function finish(photo: Photo, outcome: Outcome, info?: ImageInfo) {
  await tx(async (c) => {
    const r = await c.query(
      `UPDATE photos SET status = $2, taken_at = $3, taken_offset = $4,
              width = $5, height = $6, updated_at = now()
        WHERE id = $1 AND status = 'processing'`,
      [photo.id, outcome, info?.takenAt, info?.offset, info?.width, info?.height]);
    if (r.rowCount === 0) return;                             // duplicate or deleted (E1, E7)
    const ok = outcome === 'ready' ? 1 : 0;
    await c.query(
      `INSERT INTO push_batches (user_id, ready_count, bad_count) VALUES ($1, $2, $3)
       ON CONFLICT (user_id) WHERE state = 'open' DO UPDATE
         SET ready_count = push_batches.ready_count + EXCLUDED.ready_count,
             bad_count   = push_batches.bad_count + EXCLUDED.bad_count, last_at = now()`,
      [photo.userId, ok, 1 - ok]);
  });
}

// main/worker.ts
runConsumer({
  queue: 'photo-uploaded',
  concurrency: 2,                 // A4
  visibilityTimeoutS: 300,        // must exceed the job timeout
  jobTimeoutS: 120,
  maxReceives: 5,                 // then dead-letter; its consumer calls finish(..., 'failed')
  pauseWhen: () => !dbHealthy() || scannerStale(),   // do not use up retries in an outage
  handler: (event) => processPhoto(event, deps),     // ack only after this resolves
});
```

```sql
-- push/sender: two schedulers can run this safely; the lease covers a crash while sending
UPDATE push_batches SET state = 'sending', lease_until = now() + interval '1 minute',
       attempts = attempts + 1
 WHERE id IN (
   SELECT id FROM push_batches
    WHERE (state = 'open' AND (last_at < now() - interval '30 seconds'
                               OR opened_at < now() - interval '5 minutes'))
       OR (state = 'sending' AND lease_until < now())
    ORDER BY opened_at LIMIT 100 FOR UPDATE SKIP LOCKED)
RETURNING id, user_id, ready_count, bad_count;
```

A crash after sending can repeat a push. Use the batch ID as the collapse key so the phone replaces the first one instead of showing two.

Two library checks to do early:
- **HEIC:** confirm your `sharp`/libvips build can decode HEIC from iPhones, because the prebuilt package may not.
- **Stripping:** use a metadata tool such as ExifTool for the full-size file. Re-encoding it through `sharp` would lose quality.

## 12. EVOLUTION

What changes if 500,000 photos/day becomes normal:
- **Storage** grows to about 912 TB per year (500,000 x 365 x 5 MB). Tiering and pricing become the main engineering problem.
- **Workers:** 17.4 / 0.467 means about 38 at the daily peak. A 10x burst on top needs about 373, so negotiate quota or accept longer waits.
- **PostgreSQL** gains about 183M photo rows per year. Partition `photos` by user hash and add a read replica when the timeline needs it.
- **Queue and code shape** stay the same.

Add these only when triggered:
- A CDN, when download cost or thumbnail latency becomes a measured problem.
- A pub/sub topic, when a third independent consumer appears, such as search or face grouping.
- A second region, if N2 rises above what one region can deliver.

Open questions, with the default I used:
1. **May original EXIF be permanently deleted?** Default: yes, after 30 days, keeping only the date taken. Settle this before launch, because it cannot be undone.
2. **Is one grouped push per batch acceptable?** Default: yes.
3. **Which cloud are you on?** Default: neutral. The answer changes service names and quotas, not the design.

I checked the arithmetic and layout by hand; the skill's Python checkers needed an approval I did not have, so they did not run.
