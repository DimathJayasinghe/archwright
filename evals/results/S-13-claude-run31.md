<!-- scenario: S-13 | agent: claude | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 141 | skill: 011ba06
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 141.2, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:41Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
# Photo-sharing backend on AWS: archwright design

Mode: greenfield. Depth: standard. Scale tier: growth (1M registered users, 200,000 daily). Platform: AWS.
You gave no scale, so every input below is a labeled assumption. Change A1 to A9 and the design can be re-derived.

SUMMARY
- One API service on ECS Fargate, PostgreSQL on RDS for metadata, S3 for photos, and CloudFront for delivery.
- Photo bytes never pass through the API. Phones upload straight to S3, and Lambda makes the resized copies.
- The biggest cost risk is image delivery (about 120 TB a month), not compute. The biggest design choice is building feeds at read time (D3), which avoids a cache and a fan-out system for now.

Follows: C4 container view, modular monolith, valey-key uploads (pre-signed POST), queue-based load leveling, idempotent consumers, RFC 9457 errors, OpenID Connect sign-in, SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                               Target or measure
 F1  func   upload a photo with a caption             visible to followers p95 < 15 s after upload
 F2  func   home feed, newest first, paginated        p95 < 200 ms at the load balancer
 F3  func   follow, unfollow, block; private accounts new requests obey it at once
 F4  func   like and comment                          p95 < 200 ms; no duplicate likes
 F5  func   delete a photo                            hidden at once; files and CDN within 5 min
 N1  avail  API success rate                          99.9% per month (budget about 43 min)
 N2  durab  photos and metadata are not lost          RPO 0 on zone loss; 5 min on operator error
 N3  secur  private photos stay private               every object checked; links expire in 1 h
 N4  team   small team, no platform engineers         managed services, no clusters to run
```

Non-goals at launch: video, stories, direct messages, search, ranked feeds, push notifications.

Assumptions:
- A1: 1M registered users, 200,000 active per day.
- A2: per active user per day: 1 upload, 10 feed opens of 20 photos, 10 likes, 50 API calls in total.
- A3: peak is 5x the daily average.
- A4: an original is 3 MB; its three resized copies total 0.4 MB.
- A5: the average image delivered to a phone is 100 KB; the CDN serves 90% from cache.
- A6: a user follows 200 accounts on average, capped at 2,000.
- A7: one API task (1 vCPU) serves 100 requests/s (to be load tested).
- A8: resizing and checking one photo takes 2 seconds.
- A9: three to five backend engineers; most users are in one part of the world.

## 2. NAPKIN MATH

```text
 uploads     : 200,000 / 86,400 = 2.3/s average; x5 = about 12/s peak
               -> trivial for a queue and a database
 upload bytes: 12/s x 3 MB = 36 MB/s peak
               -> send it straight to S3, not through the API (D1)
 resizing    : 12/s x 2 s = about 24 running at once at peak
               -> small and bursty; suits functions (D4)
 API calls   : 10,000,000 / 86,400 = 116/s average; x5 = about 580/s peak
 API tasks   : ceil(580 / (100 x 0.7)) + 1 = 10 -> run 12, four per zone
               -> losing a zone leaves 8 x 100 = 800/s, above the 580/s peak
 feed reads  : 2,000,000 / 86,400 = 23/s average; x5 = about 116/s peak
 feed work   : 200 follows x 0.2 posts/day x 7 days = 280 index entries per feed
               116/s x 280 = about 32,500 entries/s at peak
               -> one PostgreSQL primary should handle this from memory (D3)
 likes       : 2,000,000 / 86,400 = 23/s average; about 116/s peak
 image views : 40,000,000 / 86,400 = 463/s average; about 2,300/s peak
               -> CDN required; S3 sees 10% = about 230/s
 delivery    : 40M x 100 KB = 4 TB/day = 120 TB/month; 2,300/s x 100 KB = about 1.8 Gbit/s
               -> the main cost driver (D6)
 photo store : 200,000 x 3.4 MB = 680 GB/day = about 248 TB/year
               originals 219 TB + resized 29 TB; the backup of originals adds 219 TB
 metadata    : photos 73M rows x 500 B = 37 GB/year; likes 730M x 100 B = 73 GB/year
               -> about 110 GB/year, fits one database
 DB sessions : 12 tasks x 10 + 50 Lambda = 170; during a rolling deploy up to 290
               -> no connection pooler needed yet
```

## 3. ARCHITECTURE

```text
┌ Mobile / web app ───────────────────────────────────────────────
│ signs in with Cognito, sends a token on every API call
└──┬─────────────────────┬───────────────────────┬────────────────
   │ 1 API calls (sync)  │ 2 upload photo (sync) │ 6 load images (sync)
   ▼                     │                       ▼
┌ WAF + ALB ─────────    │              ┌ CloudFront ─────────────
│ public, 3 zones        │              │ checks signed URLs
└──┬─────────────────    │              └──┬──────────────────────
   │ HTTPS               │                 │ on cache miss
   ▼                     │                 ▼
┌ API: ECS Fargate ──    │              ┌ S3 "resized" bucket ────
│ 12 tasks, 3 zones      │              │ 3 sizes per photo
│ users, photos,         │              └──▲──────────────────────
│ feed, social           │                 │ 5a write resized (sync)
└──┬─────────────────    ▼                 │
   │            ┌ S3 "originals" ──     ┌ Image worker: Lambda ───
   │            │ private, versioned    │ validate, moderate with
   │            └──┬────────────────    │ Rekognition, strip GPS,
   │               │ 3 event (async)    │ resize
   │               ▼                    └──▲──────────┬───────────
   │            ┌ SQS + dead-letter        │          │
   │            └──┬────────────────       │          │ 5b mark ready
   │               └── 4 job (async) ──────┘          │ (sync SQL)
   │ SQL (sync)                                       │
   ▼                                                  ▼
┌ RDS PostgreSQL, Multi-AZ ───────────────────────────────────────
│ users, follows, photos, likes, comments; standby in another zone
└──▲──────────────────────────────────────────────────────────────
   │ 7 every minute: find deleted and abandoned photos (sync SQL)
┌ Cleanup: EventBridge Scheduler + Lambda ────────────────────────
│ deletes S3 objects, invalidates CloudFront paths
└─────────────────────────────────────────────────────────────────
```

Communication map:

```text
#   From -> To              Style  Timeout  Retry          Idempotent by      On failure
C1  App -> API              sync   10 s     client, 1x     Idempotency-Key    show error
C2  App -> S3 originals     sync   60 s     client, 3x     same object key    retry upload
C3  API -> PostgreSQL       sync   2 s      none           transaction        503
C4  S3 -> SQS -> worker     async  60 s     5x, then DLQ   photo id + state   photo waits
C5  Worker -> Rekognition   sync   5 s      2x backoff     read only          job retried
C6  Worker -> S3, database  sync   5 s      via the job    fixed keys, state  job retried
C7  App -> CloudFront -> S3 sync   10 s     client, 2x     read only          placeholder
C8  Cleanup -> DB, S3, CDN  async  60 s     next minute    state = deleting   alert at 5 min
C9  App -> Cognito          sync   10 s     client         OIDC flow          old tokens work
```

## 4. DATA MODEL AND API

```text
 users   (id PK, cognito_sub UNIQUE, handle UNIQUE, is_private)
 follows (follower_id, followee_id, state)          PK(follower_id, followee_id)
                                                    index (followee_id, follower_id)
 blocks  (blocker_id, blocked_id)                   PK(both); blocking removes follow rows
 photos  (id UUIDv7 PK, owner_id, caption, state, like_count, created_at, published_at)
         index (owner_id, published_at DESC, id DESC) WHERE state = 'ready'
         UNIQUE (owner_id, idempotency_key)
 likes   (photo_id, user_id)                        PK(both), which blocks duplicates
 comments(id PK, photo_id, author_id, body)         index (photo_id, id)
```

S3 keys are derived from the photo ID: `orig/{id}` and `r/{id}/{150|600|1200}.webp`.

Consistency: writes, privacy checks, and feeds use the primary, so they are strongly consistent. A new photo appears once processing finishes.

```text
Feature F1: Upload a photo
Actors     : signed-in user
Rules      : JPEG, PNG, or HEIC; max 20 MB; 60 uploads per hour per user
States     : pending -> ready | rejected | failed;  any -> deleting -> deleted
             pending for 24 h -> deleting
Endpoints  : POST /photos, GET /photos/{id}, DELETE /photos/{id}
Jobs       : image worker, cleanup
Edge cases : E1 duplicate events, E2 abandoned upload, E3 delete while processing, E4 fake image
```

```text
POST /photos                                                    feature F1, decision D1
Auth       : Cognito access token
Input      : {caption <= 2,200 chars, content_type}; Idempotency-Key required
Steps      : 1 validate                                 -> 400
             2 count this user's photos in the last hour -> 429 with Retry-After
             3 insert photo as pending; same key returns the same photo
             4 sign an S3 POST for orig/{id}: 15 min expiry, type and 20 MB limit fixed
Response   : 201 {photo_id, upload: {url, fields}}
Retry safe : yes, by Idempotency-Key
Observe    : photo_id, outcome; metric photos_created{outcome}
```

```text
GET /feed?cursor=                                               feature F2, decision D3
Auth       : Cognito access token
Steps      : 1 read accepted follows and their ready photos, last 7 days, newest 20
             2 if fewer than 20, widen the window to 30 days, then remove it
             3 sign one CloudFront URL per image, valid 1 h (D5)
Response   : 200 {items: [{photo_id, owner, caption, like_count, images}], next_cursor}
Caching    : Cache-Control: private, no-store
Budget     : p95 < 200 ms; database < 80 ms; signing < 40 ms
```

Other endpoints: `PUT/DELETE /users/{id}/follow`, `PUT/DELETE /users/{id}/block`, `PUT/DELETE /photos/{id}/like`, and `GET/POST /photos/{id}/comments`.

Errors use RFC 9457 problem details. A photo you may not see returns 404, not 403.

## 5. REQUEST FLOWS

Upload (numbers match section 3):

```text
 App             API             Postgres        S3 / SQS        Worker
  │─1 POST /photos▶│                │               │               │
  │                │─ add pending ─▶│               │               │
  │◀╌ upload form ╌│                │               │               │
  │─2 upload bytes ────────────────────────────────▶│               │
  │◀╌ 204 ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│               │
  │                │                │               │─3,4 job ─────▶│
  │                │                │               │◀─5a resized ──│
  │                │                │◀─5b mark ready if pending ────│
  │─ GET /photos/id▶ (poll until ready)             │               │
```

Feed:

```text
 App             API             Postgres        CloudFront      S3
  │─1 GET /feed ──▶│                │               │               │
  │                │─ feed query ──▶│               │               │
  │                │◀╌ 20 photos ╌╌╌│               │               │
  │◀╌ signed URLs ╌│                │               │               │
  │─6 GET image ───────────────────────────────────▶│               │
  │                │                │               │─ on miss ────▶│
  │◀╌ image (90% from cache) ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌│               │
```

Delete: the API sets the state to `deleting`, which removes the photo from every query at once. The cleanup job then deletes the files and invalidates the CDN paths. The database row is the work queue, so there is no second write to lose.

## 6. DECISIONS

```text
D1  Upload path
    Context   : 3 MB photos, 36 MB/s at peak (F1, A4)
    Options   : (a) upload through the API  (b) pre-signed POST straight to S3
    Chosen    : (b)
    Because   : it keeps 36 MB/s and slow phone connections off the 12 API tasks
    Gave up   : validation before storage; bad files are caught by the worker instead
    Revisit if: failed uploads exceed 2% -> add multipart, resumable uploads

D2  Metadata store
    Context   : follows, likes, privacy checks, and feeds are relational (F2, F3, F4)
    Options   : (a) RDS PostgreSQL Multi-AZ  (b) Aurora PostgreSQL  (c) DynamoDB
    Chosen    : (a)
    Because   : 110 GB/year and about 580 calls/s fit one primary; (c) needs every query
                designed in advance and a separate copy of each feed
    Gave up   : Aurora's quicker failover and easier read scaling
    Revisit if: primary CPU stays above 60% at peak -> add a replica or move to Aurora

D3  Feed construction
    Context   : 116 feed reads/s at peak, 200 follows each (F2, A6)
    Options   : (a) build at read time with SQL  (b) copy each post into followers' feeds
                (c) hybrid, with large accounts handled at read time
    Chosen    : (a)
    Because   : 32,500 index entries/s is modest, while (b) turns 12 uploads/s into 2,400
                feed writes/s; (a) also applies unfollows, blocks, and deletes at once (F3, F5)
    Gave up   : the lowest read latency; accounts near the 2,000-follow cap are slower
    Revisit if: feed p95 > 200 ms for a week, or peak > 500/s -> (c) with ElastiCache

D4  Image processing
    Context   : about 24 concurrent 2 s jobs at peak, nearly idle at night (A8)
    Options   : (a) SQS + Lambda  (b) SQS + Fargate workers  (c) resize on request at the edge
    Chosen    : (a)
    Because   : it follows a 5x daily swing with no scaling rules to tune (N4), and separates
                risky image decoding from the API
    Gave up   : the lowest unit cost at steady load; Lambda time and memory limits apply
    Revisit if: jobs average > 30 s (video), or Lambda costs more than Fargate would -> (b)

D5  Private photo access
    Context   : private accounts must stay private, yet 90% of views come from the CDN (N3, A5)
    Options   : (a) public, unguessable URLs  (b) CloudFront signed URLs, 1 h  (c) API proxy
    Chosen    : (b)
    Because   : (a) leaks for good once shared; (c) puts 1.8 Gbit/s through the API
    Gave up   : instant revocation; someone removed can use an old link for up to 1 h
    Revisit if: policy needs faster revocation -> shorten the expiry to 10 min

D6  Image formats and sizes
    Context   : delivery is 120 TB/month, the largest cost driver (section 2)
    Options   : (a) serve originals  (b) three fixed WebP sizes  (c) any size on demand
    Chosen    : (b)
    Because   : a 100 KB copy instead of a 3 MB original is 30x less data (A4, A5)
    Gave up   : exact-fit sizes; a new size needs a backfill
    Revisit if: average delivered size > 150 KB -> add AVIF or another size

D7  Application style and compute
    Context   : three to five engineers, 580 calls/s at peak (A9, N4)
    Options   : (a) one modular service on Fargate  (b) microservices on EKS
                (c) Lambda behind API Gateway
    Chosen    : (a)
    Because   : 12 tasks carry the peak; no number in section 2 justifies running a cluster
    Gave up   : separate scaling and deploys per module
    Revisit if: more than 3 teams block each other's releases -> split out one module
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component        Copies    Zones   Failover            Tested          SPOF?  Fix or accepted risk
Route 53, CDN    managed   global  provider            n/a             no
ALB              managed   3       provider            n/a             no
API tasks        12        3       health checks       kill test       no
RDS PostgreSQL   1+1       2       standby promotion   failover drill  no     short write outage
S3, SQS          managed   3       provider            n/a             no
Lambda           managed   multi   provider            DLQ test        no     queue holds work
NAT gateways     3         3       one per zone        zone drill      no
Cognito          managed   region  none                outage test     yes    accepted: tokens last 1 h
Rekognition      managed   region  queue holds work    outage test     yes    accepted: photos delayed
Region           1         -       restore elsewhere   yearly drill    yes    accepted by N1
```

API path: ALB 99.99% x tasks 99.99% x database 99.95% = 99.93%, above the 99.9% of N1. These inputs are assumptions, so check them against the published SLAs.

```text
 # Component     Failure         Effect                    Detect             Mitigate
 1 PostgreSQL    primary lost    API errors until standby  5xx alert          Multi-AZ, reconnect
                                 takes over                                   with jitter
 2 PostgreSQL    slow queries    feeds slow, pool fills    feed p95, pool     2 s timeout, shed
                                                           wait time          feed before writes
 3 Image worker  crash or bug    photos stay pending       oldest job > 2 min DLQ, redrive after fix
 4 Rekognition   slow or down    photos appear late        queue age          retry; never publish
                                                                              unchecked photos
 5 CloudFront    cache hit drops S3 load and latency rise  hit rate < 80%     stable URLs per hour
 6 Cleanup       stops running   deleted files remain      oldest deleting    alert, safe to re-run
                                                           row > 5 min
 7 API           bad deploy      errors for all users      5xx, p95           canary, auto rollback
 8 Moderation    wrong result    bad photo shown, or good  user reports       report and appeal
                                 photo rejected                               queue, human review
```

Edge cases:

```text
#   Edge case                                  Handling                           Test
E1  S3 event delivered twice                   fixed keys; update only if pending  replay a job
E2  Upload form requested, never used          cleanup after 24 h                 expiry test
E3  Photo deleted while being processed        "ready" update matches no row;     race test
                                               worker removes its output
E4  Renamed file or decompression bomb         decode check, pixel cap, 60 s limit bad-file set
E5  Two photos published in the same instant   cursor uses published_at and id    paging test
E6  Viral photo: many likes on one row         insert once, short transaction     load test one row
```

Residual risk: a region-wide outage takes the service down until it is restored elsewhere.

## 8. SECURITY AND ABUSE

```text
 Threat                        Control
 Reading someone else's photo  owner, follow, and block check on every object; 1 h links (D5)
 Direct bucket access          S3 Block Public Access; CloudFront origin access control only
 Location leak                 GPS metadata stripped from resized copies; originals never served
 Malicious image files         isolated Lambda; its database role can only update photo state
 Illegal or abusive content    moderation before publishing; report button; takedown process
 Fake accounts, scraping       WAF per-IP rules, Cognito verification, per-user limits
 Stolen credentials            IAM task roles, no long-lived keys, Secrets Manager rotation
```

Rekognition moderation does not replace matching against known child-abuse material. That needs a specialist hash-matching provider and a legal reporting process **before public launch**.

## 9. DEPLOYMENT AND CLOUD MAPPING

Hosting model: serverless containers and functions, in one region across three zones.

```text
 Piece                    AWS service                    Why this one
 DNS and certificates     Route 53, ACM                  managed renewal
 API protection           WAF on the ALB                 per-IP limits, common attack rules
 API                      ECS on Fargate, ECR images     no servers or cluster (D7)
 Sign-in                  Cognito                        standard OIDC tokens
 Metadata                 RDS PostgreSQL, Multi-AZ       relational queries, standby (D2)
 Originals                S3, versioned                  durable direct uploads (D1)
 Resized photos           S3, separate bucket            can be rebuilt from originals
 Image delivery           CloudFront, signed URLs        1.8 Gbit/s at peak (D5, D6)
 Processing queue         SQS + dead-letter queue        absorbs bursts, keeps failed jobs
 Image worker             Lambda                         about 24 at once at peak (D4)
 Moderation               Rekognition                    reads directly from S3
 Cleanup schedule         EventBridge Scheduler, Lambda  one small job each minute
 Secrets and keys         Secrets Manager, KMS           rotation, encryption at rest
 Metrics, logs, traces    CloudWatch, OpenTelemetry      alarms tied to the SLOs
 Audit, threat detection  CloudTrail, GuardDuty          account-level visibility
 Backups                  AWS Backup, S3 replication     locked copy in a second account
```

Service fit, scored for this workload (judgment scores out of 5):

```text
Weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Role: API compute             Fit  Ops  Rel Cost Lock Team   Total  Rating
ECS on Fargate (chosen)         5    4    4    4    4    4    43.0  strong fit
Lambda + API Gateway            4    5    4    3    2    3    38.5  acceptable
EKS                             5    1    4    3    5    2    34.0  acceptable

Role: metadata database       Fit  Ops  Rel Cost Lock Team   Total  Rating
RDS PostgreSQL (chosen)         5    4    4    4    5    5    44.5  strong fit
Aurora PostgreSQL               5    4    5    3    4    4    43.5  strong fit
DynamoDB                        3    5    5    3    2    3    37.5  acceptable

Role: image processing        Fit  Ops  Rel Cost Lock Team   Total  Rating
Lambda (chosen)                 4    5    4    4    3    4    41.5  strong fit
Fargate workers                 4    3    4    4    4    4    38.0  acceptable
EC2 Auto Scaling                4    1    3    5    5    3    33.0  acceptable
```

RDS and Aurora are only 1 point apart, so either is reasonable. Aurora is the better pick if faster failover matters more to you than cost.

Network placement:

```text
┌ VPC, 3 availability zones ──────────────────────────────────────
│ public subnets    ALB, one NAT gateway per zone
│ private subnets   API tasks, Lambda functions
│ isolated subnets  RDS primary and standby, no internet route
│ S3 gateway endpoint: photo traffic avoids NAT charges
└─────────────────────────────────────────────────────────────────
```

Use separate AWS accounts for production, staging, and backups.

Data protection:

```text
Data class       Store            Backup                 Places              RPO    RTO  Tested
Users, photos    RDS PostgreSQL   PITR 7 days + daily    2 zones, locked     5 min  1 h  restore
metadata                          copy to the vault      vault in other acct             drill
Originals        S3               versioning +           3 zones, second     1 h    4 h  sample
                                  replication            account and region              restore
Resized photos   S3               none; rebuild          3 zones             n/a    days rebuild
Config, infra    version control  remote + IaC           2 remotes           0      2 h  rebuild
```

A zone failure loses no committed data because the standby is synchronous. The 5-minute RPO covers bad deletes and migrations. If a user deletes a photo, old versions and backup copies must also expire, for example within 30 days.

Cost drivers, in likely order (price them in the AWS calculator):
1. CloudFront delivery, 120 TB a month. Ask about committed-use pricing. A 30% smaller image format saves 36 TB.
2. S3 storage, growing 467 TB a year including the backup. Move originals to a colder class after 30 days.
3. Rekognition, about 6M images a month.
4. RDS, Fargate, Lambda, NAT gateways, and log volume.

Rollout order: accounts and network; RDS, S3, and Cognito; API; queue and worker; CloudFront; alarms and backups; load test and restore drill; then a 5% beta.

Verify before launch: Lambda concurrency and memory limits, Rekognition request quotas and image size limits, HEIC support in your image library, SQS and Fargate quotas, all SLAs, and service availability in your region.

## 10. OPERATIONS

```text
 SLI   : non-5xx rate and latency at the ALB; upload-to-ready time; CDN hit rate
 SLO   : 99.9% success per month (N1); feed p95 < 200 ms (F2); ready p95 < 15 s (F1)
 Page  : 2% of the monthly error budget burned in 1 hour; oldest image job > 5 min
 Ticket: any message in the DLQ; CDN hit rate < 80%; database CPU > 60%; disk > 70%
 Budget: AWS Budgets alert at 50%, 80%, 100%; daily delivery-volume alarm
 Deploy: pipeline with short-lived roles; 5% canary for 15 min; automatic rollback
 Schema: expand, backfill, contract; never drop a column in the same release
 Runbooks: database failover, DLQ redrive, content takedown, cost spike, restore
```

## 11. CODE SKELETON

TypeScript, since no stack was given.

```text
src/modules/{users,social,photos,feed}/   domain code, one folder per module
src/adapters/{postgres,s3,cloudfront}.ts  AWS and database code stays here
src/entry/{api,imageWorker,cleanup}.ts    three entry points, one repository
```

```sql
-- D3: feed built at read time. $2, $3 = cursor; $4 = window start
SELECT p.id, p.owner_id, p.caption, p.like_count, p.published_at
FROM follows f
CROSS JOIN LATERAL (
  SELECT * FROM photos
  WHERE owner_id = f.followee_id AND state = 'ready'
    AND (published_at, id) < ($2, $3) AND published_at > $4
  ORDER BY published_at DESC, id DESC
  LIMIT 20
) p
WHERE f.follower_id = $1 AND f.state = 'accepted'
ORDER BY p.published_at DESC, p.id DESC
LIMIT 20;
```

```typescript
// modules/photos/ports.ts
export interface PhotoRepo {
  createPending(p: NewPhoto, idemKey: string): Promise<Photo>; // same key, same photo
  countSince(ownerId: string, since: Date): Promise<number>;
  markReady(id: string): Promise<boolean>;                     // false if no longer pending
  find(id: string): Promise<Photo | null>;
}
export interface Uploads { signPost(key: string, type: string, maxBytes: number): Promise<Form>; }

// modules/photos/create.ts (D1)
export async function createPhoto(user: User, input: CreateInput, key: string, d: Deps) {
  if (await d.photos.countSince(user.id, hoursAgo(1)) >= 60) throw new RateLimited();
  const photo = await d.photos.createPending({ ownerId: user.id, ...input }, key);
  const upload = await d.uploads.signPost(`orig/${photo.id}`, input.contentType, 20_000_000);
  return { photoId: photo.id, upload };
}

// entry/imageWorker.ts (D4): safe to run twice (E1)
export async function processPhoto(id: string, d: WorkerDeps) {
  const photo = await d.photos.find(id);
  if (photo?.state !== "pending") return;
  const image = await d.images.decode(`orig/${id}`, { maxPixels: 50_000_000 }); // E4
  if (!image) return d.photos.markFailed(id);
  if (!(await d.moderation.allows(image))) return d.photos.markRejected(id);
  await Promise.all([150, 600, 1200].map((w) =>
    d.resized.put(`r/${id}/${w}.webp`, image.resize(w).stripMetadata())));      // D6
  if (!(await d.photos.markReady(id))) await d.resized.removeIfDeleted(id);     // E3
}
```

`markReady` runs `UPDATE photos SET state='ready', published_at=now() WHERE id=$1 AND state='pending'`.

## 12. EVOLUTION

- **At 10x, feeds break first.** About 1,160 reads/s means 325,000 index entries/s. Add ElastiCache and hybrid fan-out (D3), plus read replicas.
- **At 10x, delivery reaches 1.2 PB a month.** Negotiate CDN pricing and move to smaller formats (D6).
- **Likes grow to 730 GB a year at 10x.** Partition the table or move it to DynamoDB.
- **Push notifications:** add a transactional outbox, SQS, and SNS mobile push.
- **Video:** use a separate pipeline with MediaConvert. Do not stretch the image worker.
- **Second region:** only if N1 rises above 99.9%, or you gain many users on another continent.

Questions for you:
1. How many daily users and uploads do you expect? I used 200,000 of each. At 5,000, start with 2 API tasks and a small Multi-AZ database.
2. Where are your users, and are there data residency rules? I assumed one region.
3. Do you need private accounts at launch? I assumed yes. If every photo is public, plain CDN URLs replace D5.

This is a design only: nothing has been deployed to AWS. The skill's calculation and lint scripts needed an approval I didn't have, so I worked out the arithmetic and score totals by hand. Load test A7, A8, and the feed query before relying on them.
