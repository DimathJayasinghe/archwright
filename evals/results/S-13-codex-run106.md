<!-- scenario: S-13 | agent: codex | variant: skill | run: 106
     date: 2026-12-27 | exit: 0 | seconds: 126 | skill: 7307e12
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 106, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 126.0, "skill_src": "skills/archwright", "skill_tree_sha256": "d399308ec4f846c3b13bfda76c26048d4e21610f10c886fd454e229625b2d3a5", "skill_version": "7307e12", "timestamp_utc": "2026-12-27T12:03:32Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard. Scale tier: early growth.

Summary:
- A modular API handles profiles, follows, posts, likes, and feed reads.
- Photos upload directly to S3; workers create image variants; CloudFront delivers them.
- ECS Fargate, Aurora PostgreSQL, Cognito, SQS, and CloudWatch host the backend in one AWS region.

Follows: modular monolith, REST, keyset pagination, direct-to-object-storage uploads,
asynchronous image processing, multi-AZ deployment, and the AWS Well-Architected
reliability and security principles.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                           Target or measure
 F1  func   Sign up, profiles, follow, post photos  API p95 < 300 ms
 F2  func   Show a personalized recent feed         first page p95 < 500 ms
 F3  func   Upload, resize, and view photos          processed within 60 s at p95
 N1  avail  Core API and feed availability           99.9% per month
 N2  durab  Preserve confirmed posts and photos      RPO <= 5 min
 N3  secur  Private-by-default user data and media   authorize each object access
 N4  ops    Deploy and recover predictably           multi-AZ; restore drill before launch
```

Assumptions:

```text
 A1  100,000 daily active users; one AWS region; three Availability Zones.
 A2  20 feed page requests per active user per day; peak is 3x daily average.
 A3  20,000 uploaded photos/day; average original is 3 MB.
 A4  Average delivered photo bytes are 0.5 MB per feed page.
 A5  One small product team; no existing stack or compliance requirements specified.
```

Non-goals: video, live messaging, recommendation ML, multi-region active-active,
and public discovery search.

## 2. NAPKIN MATH

```text
 Feed reads : 100,000 x 20 = 2,000,000/day
              2,000,000 / 86,400 = 23.1/s average x 3 = about 69/s peak
              -> one horizontally scaled API service is a reasonable starting point.

 Uploads    : 20,000/day / 86,400 = 0.23/s average
              -> upload volume is modest; the API should not proxy photo bytes.

 Storage    : 20,000 x 3 MB x 365 = about 21.9 TB/year of originals
              -> image storage and retention are major cost and deletion concerns.

 Egress     : 2,000,000 x 0.5 MB = 1 TB/day
              1 TB/day x 8 / 86,400 = about 0.093 Gbit/s average x 3 = 0.28 Gbit/s peak
              -> CDN caching and image sizing matter more than API bandwidth.

 Availability: 99.9% permits (100 - 99.9)% x 30 days = 43.2 minutes/month
              -> use multiple AZs; a single-region outage remains an accepted risk.
```

## 3. ARCHITECTURE

```text
 Mobile / web clients
    │ 1 HTTPS API; 2 direct S3 upload; 5 image reads
    ▼
 CloudFront + AWS WAF ─────────────────────────────────────────┐
    │ 1 API requests                                           │ 5 cached variants
    ▼                                                          │
 Public ALB                                                     │
    │ 1                                                        │
    ▼                                                          │
 ECS Fargate API tasks, private subnets, 3 AZs                  │
    ├── 3 SQL ───────▶ Aurora PostgreSQL, private DB subnets    │
    ├── 4 enqueue ───▶ SQS image-work queue ──▶ Lambda worker  │
    ├── 2 presign ───▶ S3 private upload bucket                 │
    └── auth ────────▶ Cognito                                 │
                                                               │
 S3 private originals + processed variants ◀───────────────────┘
```

Communication map:

```text
#  From -> To                 Style  Protocol       Retry / failure
1  Client -> API              sync   HTTPS JSON     client retry with request key
2  Client -> S3               sync   signed PUT     retry upload; pending row expires
3  API -> Aurora              sync   SQL            timeout; return 503
4  S3 -> SQS -> Lambda        async  event / HTTPS  retries; dead-letter queue
5  Client -> CloudFront       sync   HTTPS          CDN miss reads private S3 origin
```

## 4. DATA MODEL AND API

```text
users(user_id UUID, handle UNIQUE, display_name, bio, created_at)
follows(follower_id, followed_id, created_at,
        PRIMARY KEY (follower_id, followed_id))
posts(post_id UUID, owner_id, caption, visibility, status, created_at, deleted_at)
media(media_id UUID, post_id, s3_key, width, height, status, checksum)
likes(user_id, post_id, created_at, PRIMARY KEY (user_id, post_id))

Indexes:
  follows(follower_id, followed_id)             -- who I follow
  posts(owner_id, created_at DESC, post_id)      -- profile timeline
  posts(created_at DESC, post_id)                -- recent candidates
  likes(post_id, created_at DESC)                -- post likes
  media(s3_key UNIQUE)                           -- worker callback lookup
```

Use UUIDv7 IDs for public resources. Feed and profile pages use a timestamp plus ID
cursor, not offset pagination. The first feed version reads recent posts from followed
accounts with a bounded candidate window; measure query latency before adding a
materialized feed or a separate store.

```text
POST   /v1/uploads                 -> pending media ID + short-lived upload URL
POST   /v1/posts                   -> create post referencing completed media
GET    /v1/feed?cursor=...         -> posts visible to the caller
GET    /v1/users/{id}/posts        -> profile posts
PUT    /v1/users/{id}/follow       -> follow; idempotent
DELETE /v1/users/{id}/follow       -> unfollow; idempotent
PUT    /v1/posts/{id}/like         -> like; unique constraint prevents duplicates
DELETE /v1/posts/{id}/like         -> unlike
```

Private media access is checked by the API before issuing a short-lived CloudFront
signed URL or cookie. Public posts may use a longer cache policy with versioned keys.

## 5. REQUEST FLOWS

Upload and publish:

```text
Client          API / Aurora       S3             SQS          Worker
  │ POST upload     │               │              │              │
  │────────────────▶│ insert pending│              │              │
  │◀── signed PUT ──│               │              │              │
  │──────────── PUT object ────────▶│              │              │
  │                                event───────────▶│              │
  │                                                message───────▶│
  │                                                │ validate, resize
  │                                                │ write variants to S3
  │                                                │ update media ready
  │ POST post       │               │              │              │
  │────────────────▶│ verify owner and media ready │              │
  │◀── 201 post ────│               │              │              │
```

Feed read:

```text
Client        CloudFront/WAF       API          Aurora        S3/CloudFront
  │ GET feed       │                │              │               │
  │───────────────▶│───────────────▶│ query follows and posts       │
  │                │                │─────────────▶│               │
  │                │                │◀─────────────│               │
  │◀── JSON with authorized image URLs ────────────│               │
  │ GET image URL  │                                               │
  │───────────────────────────────────────────────────────────────▶│
  │◀──────────────────────────── cached image bytes ───────────────│
```

## 6. DECISIONS

```text
D1  Modular monolith on ECS Fargate
    Context   : A1, A2, A5; about 69 feed requests/s at peak
    Options   : (a) separate services  (b) one modular API deployment
    Chosen    : (b)
    Because   : F1 and F2 share user, post, follow, and authorization data; A5 is one team
    Gave up   : independent scaling and release cadence for each domain
    Revisit if: a module needs 3x the API capacity or a separate team owns its release

D2  Aurora PostgreSQL for social and post metadata
    Context   : F1, F2; feed joins follows to recent posts and needs uniqueness
    Options   : (a) Aurora PostgreSQL  (b) DynamoDB with purpose-built feed keys
    Chosen    : (a)
    Because   : relational constraints fit follows, likes, ownership, and visibility checks
    Gave up   : easier horizontal partitioning of a single-key access pattern
    Revisit if: feed reads exceed 1,000/s sustained or measured query latency misses F2

D3  S3 direct uploads, async resizing, CloudFront delivery
    Context   : A3, A4; originals are about 21.9 TB/year before variants
    Options   : (a) API proxies image bytes  (b) client uploads directly to S3
    Chosen    : (b)
    Because   : media bytes dominate API traffic; S3 supports time-limited presigned access
    Gave up   : a multi-step pending / uploaded / processed media lifecycle
    Revisit if: upload completion or processing lag exceeds F3 for a sustained hour

D4  Single region, three AZs
    Context   : N1, A1; 99.9% allows about 43 minutes downtime/month
    Options   : (a) multi-AZ, single region  (b) active/passive second region
    Chosen    : (a)
    Because   : N1 is a regional availability target; no requirement says survive region loss
    Gave up   : service during a region-wide outage
    Revisit if: required availability rises above 99.95% or region-loss RTO is under 4 hours
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component          Copies / zones       Failover             SPOF?  Fix or accepted risk
CloudFront + WAF   managed / global     provider             no
ALB                managed / 3 AZs      provider             no
ECS API            2+ tasks / 3 AZs     health check         no
Aurora             cluster / 3 AZs      managed promotion    no     test promotion
S3                 managed              provider             no
SQS                managed              provider             no
Cognito            managed              provider             yes    auth outage blocks login
AWS region         1                    restore elsewhere    yes    accepted under N1
Deploy pipeline    one pipeline         manual runbook       yes    keep IaC and rollback steps
```

```text
Failure                  Effect                         Detection / mitigation
DB failover              brief write and read errors    retry safe requests; monitor failover
Image worker failure     uploads remain pending         DLQ, retry, replay by media ID
Duplicate S3 event       duplicate processing           worker idempotency key = media ID
Abandoned upload         orphan object or pending row   expiry job; delete unreferenced objects
Cache or CDN miss storm  higher S3 origin load          origin alarms; tune immutable variant TTL
Region outage            app unavailable                restore to secondary region; accepted risk
Bad release              API errors or wrong visibility canary, rollback, audit access logs
```

## 8. SECURITY AND ABUSE

```text
Threat / control:
- Stolen token: short token lifetime, rotation, TLS, Cognito and WAF rate rules.
- Cross-user access: server-side ownership and visibility checks on every object.
- Malicious uploads: content sniffing, size/dimension limits, decode and re-encode,
  malware checks where appropriate, strip EXIF location data.
- Public bucket exposure: S3 Block Public Access, least-privilege task roles, CloudFront OAC.
- Scraping and spam: per-account and per-IP limits, reporting, takedown, audit trail.
```

## 9. DEPLOYMENT AND CLOUD MAPPING

```text
Role                AWS service
DNS and edge        Route 53, CloudFront, AWS WAF, ACM
Authentication      Amazon Cognito User Pools
API compute         ECS on AWS Fargate behind an Application Load Balancer
Relational data     Amazon Aurora PostgreSQL in private DB subnets
Photo storage       Amazon S3, separate private upload and processed-media buckets
Image work          Amazon SQS + dead-letter queue + AWS Lambda
Secrets and keys    AWS Secrets Manager + AWS KMS
Telemetry           Amazon CloudWatch Logs, metrics, alarms, traces
Build and deploy    CodePipeline / CodeBuild or existing CI, deploy via IaC
```

Run tasks in private subnets across three AZs; expose only the ALB. Restrict S3 to
CloudFront OAC for reads and short-lived upload signatures for writes. AWS documents
presigned S3 uploads, ECS with ALB, and CloudFront OAC for private S3 origins:
[Presigned S3 uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html),
[ECS load balancing](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-load-balancing.html),
[CloudFront OAC](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html).

Cost drivers: photo egress and CDN requests first, then S3 storage, Aurora compute and
I/O, Fargate task-hours, image processing, and logs. Estimate with the AWS Pricing
Calculator for the chosen region and current request profile; no price is assumed here.

```text
Data          Store             Backup / copy                 RPO     RTO   Test
User + posts  Aurora            PITR + cross-account vault    5 min   1 h   restore drill
Photos        S3                versioning + cross-account    1 h     4 h   sample restore
                                  replication
Queue         SQS               rebuild from pending media    n/a     1 h   replay drill
Config        Git + IaC         second remote                  0       2 h   rebuild
Secrets       Secrets Manager   protected recovery procedure  0       1 h   rotation drill
```

## 10. OPERATIONS

```text
SLI / SLO : successful authenticated API requests >= 99.9% monthly (N1)
            feed first-page p95 < 500 ms; image processing p95 < 60 s (F2, F3)
Watch     : API errors and latency, DB connections and query time, queue age,
            DLQ count, upload completion, CDN cache hit rate, media egress
Rollout   : IaC change review; canary API tasks; rollback on error-budget burn
Runbooks  : database promotion, queue replay, media takedown, restore, region rebuild
```

## 11. CODE SKELETON

```text
src/
  app.py                 # HTTP routes and request validation
  identity/              # Cognito token verification and authorization (D1)
  social/                # users, follows, posts, likes (D1, D2)
  feed/                  # cursor pagination and visibility filtering (D2)
  media/                 # pending upload and signed URL lifecycle (D3)
  storage/
    postgres.py           # parameterized SQL, bounded connection pool (D2)
    s3.py                 # presign and object metadata adapter (D3)
  workers/
    image_processor.py    # idempotent media-ID consumer, resize, EXIF removal (D3)
infra/
  network/                # VPC, private/public subnets, endpoints
  api/                    # ALB, ECS service, autoscaling, WAF
  data/                   # Aurora, S3, SQS, KMS, backup policies
```

## 12. EVOLUTION

At 10x feed traffic, the likely first pressure is the relational feed query and
database connection pool. Measure query plans and hot-account behavior; then consider a
materialized feed table for ordinary accounts and read-time merge for high-follower
accounts. Add Redis only if measured repeated reads justify its invalidation and
failure-handling cost.

Open questions:

- Should profiles and posts be public by default, or private until changed?
- What photo retention and deletion policy should apply to originals and backups?
- Which AWS region should host the first deployment, based on user location and data residency?
