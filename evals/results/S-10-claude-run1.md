<!-- scenario: S-10 | agent: claude | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 233 | skill: 6755f1f
     prompt: Design the backend for our app. We expect 10 million users. -->

# App backend for 10 million users

Mode: greenfield design. Depth: standard. Scale tier: growth (10M registered users, about 2M active each day).
Platform: not stated, so this is a cloud-neutral design with AWS, Azure and Google Cloud equivalents in section 9.
You didn't say what the app does, so this assumes a typical consumer mobile and web app: accounts, profiles, posts with images, follows, a home feed and notifications. Every number below is either an assumption (labelled A1, A2, …) or worked out from one. The three questions at the end can change the design.

SUMMARY
- 10M users sounds big, but it works out to about 3,900 API requests/s and 350 writes/s at the busiest time. One well-run PostgreSQL database with read copies and a cache can carry that.
- Shape: one service built as separate modules (a modular monolith), with no stored state, running on managed containers in 3 zones. Around it: PostgreSQL, a Redis cache, file storage plus a CDN for images, and a queue with workers for slow jobs (resizing images, push notifications, building feeds).
- The three decisions that matter most: a modular monolith instead of microservices (D1), one database before splitting it across machines (D2), and building the feed when it is read rather than when a post is written (D5).

Follows: C4 container view, decision records (ADR), Twelve-Factor stateless services, modular monolith, cache-aside, transactional outbox, idempotent consumers, OAuth 2.0 / OpenID Connect, OWASP ASVS and API Security Top 10, expand-and-contract migrations, SLOs with error-budget alerts, 3-2-1 backups.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                                Target or measure
 F1  func   sign up, log in (email, Apple, Google)      p95 < 500 ms
 F2  func   read and edit profiles, follow others       p95 < 200 ms reads
 F3  func   create posts with up to 4 images           post visible to author at once
 F4  func   home feed of followed users' posts          p95 < 300 ms, new posts within 1 min
 F5  func   push and in-app notifications               delivered within 30 s at p95
 N1  avail  core API (F1 to F4) available               99.9% per month (about 43 min budget)
 N2  durab  acknowledged writes are never lost          RPO 0 in-region, RPO 15 min cross-region
 N3  secur  user data private, abuse limited            per-user rate limits, GDPR-style delete
 N4  team   small team (assumed 4 to 8 engineers)       no dedicated platform team
```

Non-goals: real-time chat, video, full-text search across all posts, running in several regions at once, payments. Each needs its own design if it comes into scope (section 12).

Assumptions:
- A1: 10M registered users; 20% are active on a given day = 2M daily active users (DAU).
- A2: each DAU makes 50 API reads and 5 writes per day (1 of the writes is a post).
- A3: the busiest hour has 3x the daily average traffic.
- A4: a post row is about 1 KB including indexes; other rows (likes, follows) are about 200 B.
- A5: 10% of DAU upload one image per day, 500 KB after the app shrinks it; each DAU views 20 images per day at about 200 KB (thumbnails).
- A6: one API container (1 vCPU, 2 GB) handles about 500 requests/s at 70% CPU. A load test must confirm this.
- A7: the median user follows 200 accounts; a few accounts have over 1M followers.

## 2. NAPKIN MATH

```text
 reads     : 2M DAU x 50 / 86,400 s               = about 1,160/s avg, x3 = about 3,500/s peak
 writes    : 2M DAU x 5  / 86,400 s               = about 116/s avg,   x3 = about 350/s peak
             -> 3,850 req/s peak in total; 350 writes/s is easy for one PostgreSQL primary
 db reads  : 3,500/s x (1 - 0.8 cache hit)        = about 700/s reach the database
             -> one primary plus 2 read replicas has wide headroom (D2, D3)
 rows      : 2M posts/day x 1 KB                  = 2 GB/day; + 8M small rows x 200 B = 1.6 GB/day
             = about 3.6 GB/day x 365             = about 1.3 TB/year; x2 (primary + standby)
             -> fits one database for 2 to 3 years; plan partitioning at 4 TB (D2 revisit)
 media in  : 2M x 10% x 500 KB                    = 100 GB/day = about 36 TB/year in object storage
 media out : 2M x 20 x 200 KB = 8 TB/day / 86,400 = about 93 MB/s = 0.74 Gbit/s avg, 2.2 peak
             -> must go through a CDN, not the API servers (D4)
 API fleet : ceil(3,850 / (500 x 0.7)) + 1        = 12 containers, 4 per zone across 3 zones (A6)
 hot set   : 2M DAU x 2 KB profile = 4 GB; 7 days of posts 14M x 1 KB = 14 GB; sessions 1 GB
             -> about 20 GB of cache: one Redis primary + replica, 2x headroom
 feed fan  : 2M posts/day x 200 followers (A7)    = 400M feed inserts/day = 4,600/s avg
             -> push-on-write to every follower is 13x the whole write load; pull instead (D5)
 push      : 2M DAU x 5 notifications / 86,400    = about 116/s avg, 350/s peak -> one worker pool
```

What the numbers require: a CDN for images, a cache in front of the database, background workers for images and notifications, and a feed that isn't copied to every follower when someone posts. They do not require splitting the database, microservices, Kafka, or more than one region.

## 3. ARCHITECTURE

```text
 Mobile and web clients
    │ 1 HTTPS (API)                               │ 2 HTTPS (images, static)
    ▼                                             ▼
 ┌────────────────────────────────────┐   ┌──────────────────────────────┐
 │ WAF + load balancer (managed)      │   │ CDN (cached media, 1 day+)   │
 └─────────────────┬──────────────────┘   └──────────────┬───────────────┘
                   │ 3                                    │ 8 on cache miss
                   ▼                                      ▼
 ┌────────────────────────────────────┐ 7 presign ┌──────────────────────────────┐
 │ API: modular monolith, stateless   │──────────▶│ Object storage (originals,   │
 │ 12 containers in 3 zones           │           │ thumbnails), private bucket  │
 │ modules: auth, users, posts, feed, │           └──────────────────────────────┘
 │ notifications, moderation          │                          ▲
 └───┬───────────────┬────────────┬───┘                          │ 11 write thumbnails
     │ 4 cache       │ 5 SQL      │ 6 enqueue via outbox         │
     ▼               ▼            ▼                              │
 ┌────────────┐ ┌────────────────────────┐ ┌──────────────┐ 9 ┌────────────────────────┐
 │ Redis      │ │ PostgreSQL             │ │ Queue        │──▶│ Workers (same codebase)│
 │ cache,     │ │ primary + sync standby │ │ (managed)    │   │ images, push, emails,  │
 │ sessions,  │ │ + 2 async read replicas│ └──────────────┘   │ feed warm, deletes     │
 │ rate limits│ └────────────────────────┘                    └───────────┬────────────┘
 └────────────┘                                                           │ 10 send
                                                                          ▼
                                                   ┌────────────────────────────────────┐
                                                   │ APNs / FCM push, email provider    │
                                                   └────────────────────────────────────┘
```

```text
 Communication map
 #   From      To               Kind    Why this kind
 1   client    load balancer    sync    user waits for the answer
 2   client    CDN              sync    media served at the edge, never by the API (D4)
 3   LB        API              sync    round robin, health-checked
 4   API       Redis            sync    timeout 20 ms; on failure fall through to the database
 5   API       PostgreSQL       sync    writes to primary; reads to replicas or primary (D3)
 6   API       outbox -> queue  async   enqueue in the same transaction as the write (D6)
 7   API       object storage   sync    issue a presigned upload URL; bytes skip the API
 8   CDN       object storage   sync    origin pull on miss
 9   queue     workers          async   at-least-once; consumers are idempotent
 10  workers   push, email      async   retry with backoff; dead-letter after 5 tries
 11  workers   object storage   async   resized thumbnails, then mark post media ready
```

## 4. DATA MODEL AND API

```text
 users(id PK uuidv7, email UNIQUE, handle UNIQUE, name, avatar_key, created_at, deleted_at)
 identities(user_id FK, provider, subject, UNIQUE(provider, subject))     -- Apple, Google, email
 sessions: Redis, key = hash(refresh token), TTL 30 days; access tokens are 15-min JWTs
 follows(follower_id, followee_id, created_at, PK(follower_id, followee_id))
         index (followee_id, follower_id)                    -- "who follows me", fan-out
 posts(id PK uuidv7, author_id, body, media jsonb, status, created_at)
         index (author_id, id DESC)                          -- profile and feed pull
 likes(post_id, user_id, created_at, PK(post_id, user_id))   counters in posts.like_count,
                                                             updated by a batch worker
 notifications(user_id, id uuidv7, kind, payload jsonb, read_at, PK(user_id, id))
 outbox(id bigserial, topic, payload jsonb, created_at, sent_at)   -- D6
 devices(user_id, push_token UNIQUE, platform, updated_at)
```

Each index above exists for a specific lookup: by id, by author newest first, by follower, by followee, and by user newest first. IDs are UUIDv7: they sort by time and the app creates them, so no central counter is needed.

```text
 Endpoint cards (all under /v1, JSON, bearer token, cursor pagination)
 POST /v1/auth/token        exchange OIDC code or password -> access + refresh token
                            limits: 5/min per IP+account; lockout with backoff
 GET  /v1/users/{id}        profile; cached 60 s; 404 if deleted
 PUT  /v1/me                edit profile; If-Match version to stop lost updates
 POST /v1/follows/{id}      idempotent (PK); 201 or 200 if already following
 POST /v1/media/uploads     -> {upload_url, media_key}; presigned PUT, 10 MB, image types only
 POST /v1/posts             {body, media_keys[]}; Idempotency-Key header required -> 201
 GET  /v1/feed?cursor=      -> {items[], next_cursor}; 20 items per page
 GET  /v1/notifications     newest first, cursor-paginated
 POST /v1/devices           register a push token
 DELETE /v1/me              account deletion: 202, async purge job within 30 days (N3)
 Errors: RFC 9457 problem details; 429 with Retry-After; 409 on version conflict
```

How fresh each kind of data is:
- **Always current:** logins, follows and new posts are written to the main database and read back from it.
- **Your own post:** for 10 seconds after you post, your reads come from the main database, so you always see what you just wrote (D3).
- **Up to 1 minute behind:** feeds, like counts and notification badges (F4).

## 5. REQUEST FLOWS

Create a post with an image (F3):

```text
 Client           API              Object store     PostgreSQL       Queue        Worker
   │─ POST uploads ─▶│                    │                │              │            │
   │◀╌ presigned URL╌│                    │                │              │            │
   │──────── PUT image bytes ────────────▶│                │              │            │
   │─ POST /posts ──▶│                    │                │              │            │
   │                 │─ BEGIN; insert post (pending) + outbox row; COMMIT ─▶│            │
   │◀╌ 201 post ╌╌╌╌╌│                    │                │              │            │
   │                 │      outbox relay ─────────────────▶│─ publish ───▶│            │
   │                 │                    │                │              │─ deliver ─▶│
   │                 │                    │◀╌╌╌ read original, write thumbnails ╌╌╌╌╌╌│
   │                 │                    │                │◀── status = ready ────────│
```

Read the home feed (F4, D5):

```text
 Client           API                     Redis                    Read replica
   │─ GET /feed ────▶│                        │                          │
   │                 │─ get feed:{user}:p1 ──▶│                          │
   │                 │◀╌ hit (TTL 60 s) ╌╌╌╌╌╌│                          │
   │                 │   on miss: followee ids (cached), then          │
   │                 │──── newest posts WHERE author_id IN (...) LIMIT 20 ────────▶│
   │                 │◀╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌ rows ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│
   │                 │─ set page, TTL 60 s ──▶│                          │
   │◀╌ 200 items ╌╌╌╌│                        │                          │
```

Post lifecycle (state):

```text
 pending ──thumbnails ok──▶ ready ──user deletes──▶ deleted ──purge job 30 d──▶ (gone)
    │                         │
    └──worker fails 5x──▶ failed (author sees retry)
                              └──moderation flag──▶ hidden ──appeal ok──▶ ready
```

## 6. DECISIONS

```text
D1  Architecture style: modular monolith
    Context   : 4 to 8 engineers (N4), one product, 3,850 req/s peak (section 2)
    Options   : (a) microservices per domain  (b) modular monolith with enforced module
                boundaries, plus workers from the same codebase
    Chosen    : (b)
    Because   : 12 containers of one service carry the peak (A6); microservices would add
                service-to-service calls, distributed transactions, and per-service pipelines
                for a team of N4 size with no platform engineers
    Gave up   : independent scaling and deploys per module; one bad module can crash the process
    Revisit if: more than about 3 teams step on each other's releases, or one module needs 10x the
                compute of the rest -> extract that module along its existing boundary

D2  Primary database: one PostgreSQL cluster
    Context   : relational data (users, follows, posts), 350 writes/s peak, 1.3 TB/year (sec. 2)
    Options   : (a) PostgreSQL primary + sync standby + read replicas  (b) a distributed SQL or
                wide-column store sharded from day one
    Chosen    : (a)
    Because   : 350 writes/s and 700 reads/s after cache are well within one primary; 1.3 TB/year
                fits for 2 to 3 years; joins and unique constraints (handle, email) stay simple
    Gave up   : write scaling beyond one node; a large migration if growth far exceeds A1 and A2
    Revisit if: primary CPU above 60% at peak for a week, or data passes 4 TB -> partition posts by
                time first, then shard by user_id (or move posts to a distributed SQL store)

D3  Read scaling: cache-aside Redis plus read replicas
    Context   : 3,500 reads/s peak, p95 < 200 ms (F2, F4)
    Options   : (a) all reads on the primary  (b) Redis cache-aside + 2 async replicas
    Chosen    : (b)
    Because   : 80% cache hits cut database reads to 700/s; replicas take feed queries off the
                primary; a 20 GB hot set (section 2) fits one Redis node with room
    Gave up   : stale reads up to the replica lag or cache TTL (60 s); a second store to operate
    Revisit if: replica lag above 5 s at p99 or hit rate below 70% -> re-check keys and TTLs

D4  Media: direct upload to object storage, served by a CDN
    Context   : 100 GB/day in, 0.74 Gbit/s average and 2.2 Gbit/s peak out (section 2)
    Options   : (a) upload and download through the API  (b) presigned upload, CDN download
    Chosen    : (b)
    Because   : 2.2 Gbit/s of image bytes through the API would need more containers than all
                API logic does; the CDN serves repeat views from the edge
    Gave up   : request-time control over each image fetch (use signed URLs for private media)
    Revisit if: private or paid media appears -> signed CDN URLs with short expiry

D5  Home feed: pull on read, cached per user
    Context   : F4; median 200 followees; a few accounts with 1M+ followers (A7)
    Options   : (a) fan-out on write into per-user feed lists  (b) pull: query recent posts of
                followees at read time, cache the first page 60 s  (c) hybrid
    Chosen    : (b)
    Because   : (a) means 400M inserts/day, 13x the entire write load, and a 1M-insert burst per
                celebrity post; (b) is one indexed query per cache miss on a replica
    Gave up   : feed queries get slower for users following thousands of accounts; no ranking
    Revisit if: feed p95 above 300 ms or users follow more than 2,000 on average -> (c) hybrid:
                fan-out on write for normal authors, pull for large ones

D6  Async work: transactional outbox plus a managed queue
    Context   : thumbnails, push (F5), deletes (N3) must not be lost or slow the request
    Options   : (a) publish to the queue after commit  (b) write an outbox row in the same
                transaction, a relay publishes it  (c) a log stream such as Kafka
    Chosen    : (b) with a managed queue
    Because   : (a) loses the message if the process dies between commit and publish (N2);
                116 to 350 messages/s needs no stream platform; replay is not a requirement
    Gave up   : event replay and many independent consumers of the same event
    Revisit if: 3 or more consumers need the same events, or analytics needs replay -> add a
                stream fed from the outbox

D7  Hosting: managed containers, not self-run Kubernetes
    Context   : N4 (no platform team), 12 containers plus workers
    Options   : (a) managed Kubernetes  (b) serverless or managed containers
    Chosen    : (b)
    Because   : two deployables (API, worker) do not justify running a cluster with a team of N4
    Gave up   : fine-grained scheduling, sidecars, some cost efficiency at large scale
    Revisit if: more than about 10 deployables or a dedicated platform engineer joins -> (a)
```

## 7. FAILURE MODES

Single point of failure check (the main API path, then the background paths):

```text
Component        Copies       Zones  Failover             Tested          SPOF?  Fix or accepted
DNS + CDN        managed      global provider             n/a             no
WAF + LB         managed      3      provider             n/a             no
API containers   12           3      health checks        kill test       no
Redis            1 + replica  2      replica promotion    failover drill  no     DB absorbs misses
PostgreSQL       1 + standby  2-3    auto promotion       failover drill  no     RTO 1 to 2 min
Queue            managed      3      provider             n/a             no
Outbox relay     2 (lease)    2      lease takeover       kill test       no
Push (APNs/FCM)  1 each       -      queue holds work     outage test     yes    accepted (F5 delay)
Identity (OIDC)  per provider -      email login remains  n/a             yes    accepted
Region           1            -      restore elsewhere    yearly drill    yes    accepted by N1
Deploy pipeline  1            -      manual runbook       game day        yes    runbook
```

Path availability: `napkin.py chain 99.99 99.99 99.9x3 99.95x2 99.9x2` gives 99.98%, about 9 minutes of downtime per month. The inputs, in order, are DNS and CDN, the load balancer, the API in 3 zones, the database pair and the cache pair. That is inside N1 (99.9%), assuming the parts fail independently. A whole region failing is the shared risk this doesn't cover.

```text
  # Component      Failure            Effect                  Detect            Mitigate
  1 PostgreSQL     primary dies       writes fail 1 to 2 min  health, errors    auto failover to
                                                                                sync standby
  2 PostgreSQL     slow query, lock   all requests slow       p99, lock waits   statement timeout
                                                                                2 s, pool limits
  3 Redis          node lost          DB reads up 5x          hit-rate alert    replica, request
                                                                                coalescing
  4 Read replica   lag grows          stale feeds             lag over 5 s      route to primary
  5 Queue/workers  backlog            thumbnails, push late   queue age alert   autoscale workers
  6 Image worker   bad image crashes  post stuck pending      dead letters      failed state after
                                                                                5 tries
  7 Celebrity post cache stampede     hot key, DB spike       per-key QPS       single-flight,
                                                                                stale-while-reval
  8 Bad deploy     errors, bad data   SLO burn                canary SLIs       canary 5%, auto
                                                                                rollback
  9 Migration      long table lock    outage                  lock wait alert   expand-contract,
                                                                                lock_timeout 5 s
 10 Zone loss      third of fleet     less capacity           LB health         N+1 sizing (sec 2)
```

Edge cases:
- E1 Double-tap on "post": the same Idempotency-Key returns the first post, so no duplicate is created.
- E2 Follow and unfollow at the same moment: the primary key on (follower, followee) prevents duplicates, and the last write wins on delete.
- E3 Image uploaded but the post is never created: a cleanup job deletes uploaded images older than 24 h that no post uses.
- E4 The queue delivers a message twice: workers check the message id, and writing a thumbnail again just overwrites the same file.
- E5 A push token moves to a new account: UNIQUE(push_token) points it at the new user, so the old account stops getting those notifications.
- E6 An account is deleted while jobs for it are queued: jobs check deleted_at and skip.
- E7 Clocks differ slightly between containers: UUIDv7 order can be off by milliseconds. Paging uses the id, which always gives a stable order even if it isn't perfectly by time.
- E8 Someone takes a handle that was just freed: the UNIQUE constraint decides who gets it, and freed handles are held back for 30 days.

Remaining risk: if the whole region goes down, the service is down until it is restored in another region (RTO 4 h).

## 8. SECURITY AND ABUSE

```text
 Threat                         Control
 Account takeover               OIDC (Apple, Google), Argon2id passwords, breached-password check,
                                login rate limits, optional TOTP, refresh-token rotation
 Broken object authorization    check ownership on every object in the service layer (OWASP API1);
                                tests for every endpoint that takes an id
 Scraping and enumeration       UUIDv7 ids, per-user and per-IP rate limits in Redis, WAF bot rules
 Malicious uploads              presigned PUT limited to 10 MB and image types; re-encode in the
                                worker (strips EXIF location); private bucket, CDN origin access
 Spam and abuse content         new-account limits, report endpoint, moderation module, hidden state
 Secrets leakage                secrets manager, workload identity, no keys in code or images
 Data exposure                  TLS everywhere; encryption at rest; PII columns limited in logs
 Privacy law (GDPR-style)       export and delete endpoints; purge job removes rows, media, backups
                                age out within retention
```

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting: managed containers (D7) in one region with three availability zones. Pick the region nearest most of your users. Add a second region only for the reasons listed in section 12.

```text
 Component         AWS                       Azure                        Google Cloud
 API, workers      ECS Fargate + ALB         Container Apps               Cloud Run
 PostgreSQL        RDS or Aurora PostgreSQL  Database for PostgreSQL      Cloud SQL or AlloyDB
                   Multi-AZ                  Flexible Server (zone HA)    (regional HA)
 Redis             ElastiCache               Azure Cache for Redis        Memorystore
 Queue             SQS                       Service Bus                  Pub/Sub or Cloud Tasks
 Object storage    S3                        Blob Storage                 Cloud Storage
 CDN               CloudFront                Front Door                   Cloud CDN
 WAF               AWS WAF                   Front Door WAF               Cloud Armor
 Push / email      SNS or direct APNs/FCM;   Notification Hubs; ACS       FCM direct;
                   SES                       Email                        third-party email
 Secrets           Secrets Manager, KMS      Key Vault                    Secret Manager, KMS
 Observability     CloudWatch, X-Ray         Azure Monitor                Cloud Monitoring, Trace
```

Cloud service names and features change, so check each against the provider's current documentation before choosing.

Network: containers and data stores sit in private subnets, and only the load balancer and CDN are public. File storage is reached through private endpoints, so image traffic doesn't pass through the NAT gateway and add charges there.

Cost drivers (price them with the provider's calculator; none of these figures are prices from memory):
- **CDN traffic out:** the largest line, about 240 TB/month (8 TB/day x 30 from section 2).
- Database instance and storage.
- Container vCPU-hours.
- Cache node-hours.
- File storage, growing about 36 TB/year.
- NAT gateway traffic and log volume.

Data protection follows the 3-2-1 rule (three copies, two kinds of storage, one copy in a separate account that can't be changed):

```text
Data class       Store           Backup                  Places                RPO     RTO
Users, posts     PostgreSQL      PITR 7 to 35 days +     3 zones + other       0 / 15m 1 h / 4 h
                                 daily snapshot copied   region, locked vault  (zone / region)
Media            object storage  versioning + cross-     2 regions             15 min  4 h
                                 region replication
Sessions, cache  Redis           none (rebuildable)      -                     n/a     minutes
Queue messages   queue + outbox  outbox rows kept 7 d    database              0       replay
Infra, config    version control IaC (Terraform etc.)    2 remotes             0       2 h
```

Restoring a backup into a fresh environment must work before launch, and then gets practised every quarter.

## 10. OPERATIONS

```text
 SLI    : success rate (non-5xx) and latency at the load balancer, per endpoint group
 SLO    : 99.9% success per month (N1); p95 < 200 ms profile, < 300 ms feed (F2, F4);
          push delivered within 30 s p95 (F5, measured from queue age)
 Alert  : page on fast error-budget burn (2% in 1 h); ticket on slow burn (10% in 3 d)
 Watch  : DB CPU and connections, replica lag, cache hit rate, queue age, dead letters,
          5xx by module, login failure rate, signups per IP
 Roll   : CI -> staging -> canary 5% for 15 min -> full; automatic rollback on SLI breach;
          feature flags for risky features; migrations expand then contract, lock_timeout 5 s
 Tests  : unit and module contract tests in CI; load test at 2x peak (7,700 req/s) before
          launch; failover drills for DB and cache; restore drill
 Runbook hooks : DB failover, replica lag, cache loss, queue backlog, abuse wave, bad deploy
```

## 11. CODE SKELETON

You didn't name a language, so this sketch uses TypeScript (Node.js). The same shape works in Go, Kotlin or Python.

```typescript
// src/modules/posts/service.ts: D1 module boundary; other modules call this, never its tables
export class PostService {
  constructor(private db: Db, private cache: Cache, private outbox: Outbox) {}

  async create(userId: string, input: NewPost, idemKey: string): Promise<Post> {
    const prior = await this.cache.get(`idem:${userId}:${idemKey}`);  // E1 double tap
    if (prior) return JSON.parse(prior);
    return this.db.tx(async (tx) => {                                // D2 primary, one tx
      const post = await tx.posts.insert({
        id: uuidv7(), authorId: userId, body: input.body,
        media: input.mediaKeys, status: "pending",
      });
      await this.outbox.add(tx, "post.created", { postId: post.id }); // D6 same transaction
      await this.cache.set(`idem:${userId}:${idemKey}`, JSON.stringify(post), 86_400);
      return post;
    });
  }
}

// src/modules/feed/service.ts: D5 pull on read, D3 cache-aside
export async function homeFeed(userId: string, cursor?: string): Promise<Page<Post>> {
  const key = `feed:${userId}:${cursor ?? "first"}`;
  const hit = await cache.get(key, { timeoutMs: 20 });               // D3: fall through on error
  if (hit) return JSON.parse(hit);
  const followees = await follows.followeeIds(userId);               // cached 5 min
  const posts = await replica.query(                                 // D3 read replica
    `SELECT * FROM posts WHERE author_id = ANY($1) AND status = 'ready'
       AND ($2::uuid IS NULL OR id < $2) ORDER BY id DESC LIMIT 20`,
    [followees, cursor ?? null], { statementTimeoutMs: 500 });
  const page = { items: posts, nextCursor: posts.at(-1)?.id };
  await cache.set(key, JSON.stringify(page), 60);                    // F4: within 1 minute
  return page;
}

// src/workers/thumbnails.ts: D6 idempotent consumer, E4 duplicates, E6 deleted accounts
export async function onPostCreated(msg: { postId: string }) {
  const post = await db.posts.get(msg.postId);
  if (!post || post.status !== "pending") return;                    // already done or deleted
  for (const key of post.media) await resizeAndStore(key);           // overwrite is idempotent
  await db.posts.update(post.id, { status: "ready" });
}
```

Note: this sketch records the Idempotency-Key in Redis. For a strict no-duplicates guarantee, store it in an `idempotency_keys` table inside the same database transaction as the post.

## 12. EVOLUTION

- **10x users (100M users, 20M active daily):** about 38,500 requests/s and 3,500 writes/s at peak. The main PostgreSQL database (D2) runs out first. The fix is to split the posts table by month, then spread users across several databases or move posts to a distributed SQL database. Feeds switch to the hybrid model (D5 option c), and Redis becomes a cluster.
- **Search over posts:** add a search index (OpenSearch or similar) fed from the outbox (D6).
- **Real-time features (chat, live counts):** add a WebSocket gateway layer. This needs its own design.
- **Multiple regions:** only if the availability target rises to 99.99%, or users spread across continents and complain about speed. It needs a global database or assigning each user a home region.
- **More teams:** past about 3 teams, pull the first module out into its own service, most likely notifications or media (D1).

Open questions (the design uses the default in brackets):
1. What does the app actually do? [a social app with posts, images, follows and a feed] A marketplace, chat or fintech app would change the data model and decisions D5 and D6.
2. Which cloud and which backend language? [cloud-neutral design; TypeScript sketch]
3. What does "10 million users" mean: registered or active daily, and where are they? [10M registered, 2M active daily, one geography] If 10M are active daily, multiply every number in section 2 by 5.
