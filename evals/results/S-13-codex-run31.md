<!-- scenario: S-13 | agent: codex | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 115 | skill: 011ba06
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 115.3, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:15Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
Greenfield design · AWS cloud mapping · Standard depth

Assumption: a launch tier of 100,000 daily active users. The AWS services below are a concrete hosting design; this workspace can’t provision them.

Follows: modular monolith, direct-to-object-storage uploads, cache-aside delivery through a CDN, and asynchronous image processing and feed fan-out. AWS service names and the cited behavior were checked against public AWS docs on 2026-12-26.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type   Target
F1  func   Create accounts, follow users, publish photos, and view a home feed.
F2  func   Upload photos directly from the client; produce display-sized variants.
F3  func   Users can delete posts; private media requires authorization.
N1  avail  99.9% monthly API success target (about 43 minutes of error budget).
N2  perf   Feed API p95 < 300 ms; post processing usually visible within 30 s.
N3  durab  A confirmed post is retained; target RPO <= 5 min, RTO <= 1 h.
```

Non-goals: video, chat, live streaming, advanced ranking, and multi-region active-active.

```text
A1  1,000,000 registered users; 100,000 daily active users.
A2  Each active user reads 20 feed pages and posts 0.2 times daily.
A3  Each post has 2 photos; original average size is 3 MB.
A4  Peak traffic is 3x daily average; average rendered photo is 100 KB.
A5  Median account follows 200 users; celebrity accounts can exceed 1M followers.
A6  Keep originals and variants for 2 years; retain up to 500 feed entries per user.
```

## 2. NAPKIN MATH

```text
Feed reads     : 100,000 x 20 / 86,400 = 23/s average; x3 = 69/s peak
                 -> modest API load; database query shape matters more than raw RPS.
Posts          : 100,000 x 0.2 / 86,400 = 0.23/s; x3 = 0.7/s
Photo uploads  : 0.23 x 2 = 0.46/s average; x3 = 1.4/s
                 -> uploads should bypass API servers and go straight to S3.
Original bytes : 100,000 x 0.2 x 2 x 3 MB = 120 GB/day
                 -> 120 GB x 365 x 2 = about 88 TB over 2 years, before variants.
Feed fan-out   : 0.23 posts/s x 200 followers = 46 feed inserts/s average
                 -> small at median; 1M inserts for a celebrity post needs a hybrid path.
Rendered bytes : 100,000 x 20 x 10 photos x 100 KB = 2 TB/day
                 -> 2 TB x 8 / 86,400 = about 185 Mbit/s average; x3 = 555 Mbit/s peak.
                 -> CDN caching and smaller thumbnails are essential.
```

## 3. ARCHITECTURE

```text
 Mobile / web clients
    │
    ├── 1 Sign in ─────────────▶ Cognito
    │
    └── 2 HTTPS API ───────────▶ CloudFront + WAF
                                      │
                                      ▼
                                Application Load Balancer
                                      │
                                      ▼
                                ECS Fargate API
                                 │       │       │
                  3 metadata ────┘       │       └── 4 jobs ──▶ SQS
                         │                │                         │
                         ▼                ▼                         ▼
                    RDS PostgreSQL   S3 private media          Fargate workers
                         ▲                ▲                         │
                         │                └── 5 upload/download     │
                         │                     via signed URLs       │
                         └── 6 feed/post data ◀─────────────────────┘
                                     
 Media delivery: Client ── 7 signed CloudFront URL ──▶ CloudFront ──▶ S3
```

1. Cognito signs users in and issues tokens.
2. API calls pass through CloudFront/WAF and an ALB to the stateless API.
3. The API stores users, follows, posts, and feed pointers in RDS PostgreSQL.
4. The API queues image processing and feed work in SQS; workers retry and use a dead-letter queue.
5. Clients upload to S3 with short-lived presigned URLs. The worker checks content, strips location metadata, and creates variants.
6. The feed stores post IDs; the API hydrates post details and checks visibility before returning them.
7. Media uses CloudFront with signed access. The S3 bucket stays private behind CloudFront origin access control. AWS documents [presigned S3 uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) and [private CloudFront content](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PrivateContent.html).

## 4. DATA MODEL AND API

```text
users(user_id PK, handle UNIQUE, profile_fields, created_at)
follows(follower_id, followed_id, created_at, PK(follower_id, followed_id))
       index: (followed_id, follower_id)
posts(post_id PK, owner_id, caption, visibility, status, created_at, deleted_at)
       index: (owner_id, created_at DESC)
media(media_id PK, post_id, s3_key, variant, content_type, bytes, checksum, status)
feed_entries(user_id, created_at, post_id, PK(user_id, created_at, post_id))
       index: (user_id, created_at DESC)
```

Feed entries are pointers, not copied post content. Reads recheck post status, visibility, blocks, and follow access so deleted or newly private posts aren’t returned from stale feed rows.

```text
POST   /v1/uploads                 -> media_id, presigned upload URL
POST   /v1/posts                   -> post_id, status=pending
GET    /v1/feed?cursor=...         -> items, next_cursor
POST   /v1/users/{id}/follow       -> 204
DELETE /v1/users/{id}/follow       -> 204
DELETE /v1/posts/{id}              -> 204
GET    /v1/posts/{id}              -> post and short-lived media URLs
```

Use opaque keyset cursors, not large offsets. Derive the acting user from the verified token, never a client-supplied owner ID. Make post creation idempotent with an `Idempotency-Key`.

## 5. REQUEST FLOWS

Upload and publish:

```text
Client       API          RDS          S3          SQS       Worker
  │─ request upload ────▶│             │            │           │
  │                      │─ pending ──▶│            │           │
  │◀─ signed PUT URL ────│             │            │           │
  │──────────── upload photo ─────────▶│            │           │
  │─ confirm upload ────▶│             │            │           │
  │                      │──────── process job ────▶│           │
  │                      │             │            │─ consume ▶│
  │                      │             │◀─ read/write variants ─│
  │                      │◀──── mark media ready and fan out ───│
```

Feed read: API validates the token, reads a page of feed pointers, hydrates posts, filters deleted/private/blocked content, and returns short-lived media URLs. For high-follower accounts, skip write-time fan-out and merge their recent posts at read time.

## 6. DECISIONS

```text
D1  Modular monolith on ECS Fargate
    Context   : 100k DAU, one product team assumed (A1).
    Options   : (a) separate microservices  (b) modular monolith
    Chosen    : (b)
    Because   : 69 peak feed reads/s (A2, A4) does not require independent service fleets.
    Gave up   : independently scaling or deploying each domain.
    Revisit if: teams need independent releases or one module needs 10x the API capacity.

D2  RDS PostgreSQL for social and feed metadata
    Context   : follows, posts, visibility, and feed access patterns (F1, F3).
    Options   : (a) DynamoDB  (b) PostgreSQL
    Chosen    : (b)
    Because   : relational follow and visibility rules benefit from transactions and indexes;
                expected feed rows are 100,000 x 500 = 50M pointers (A1, A6).
    Gave up   : DynamoDB-style partition scaling and serverless idle cost.
    Revisit if: measured database capacity is reached after indexes and query tuning.

D3  Direct S3 upload; asynchronous media pipeline
    Context   : 1.4 peak photo uploads/s, 3 MB originals (A3, A4).
    Options   : (a) proxy uploads through API  (b) client uploads to S3
    Chosen    : (b)
    Because   : upload traffic would otherwise consume API bandwidth and worker time.
    Gave up   : simpler upload validation before storage; pending objects need cleanup.
    Revisit if: a compliance requirement forbids direct client-to-storage transfer.

D4  Hybrid feed fan-out
    Context   : median 200 followers and possible 1M-follower accounts (A5).
    Options   : (a) fan out every post on write  (b) fan out on read
                (c) hybrid by follower count
    Chosen    : (c)
    Because   : one celebrity post creates 1M writes under (a), while median posts need only 200.
    Gave up   : a single simple feed-read path.
    Revisit if: celebrity merges make feed p95 exceed 300 ms (N2).
```

## 7. FAILURE MODES

```text
Component       Copies / zones     Failure effect             Mitigation / accepted risk
API             >=2 / 3            Requests fail               ALB health checks, autoscaling
RDS             Multi-AZ           Writes pause on failover     Retry safe transactions; drill
S3              Managed            Media unavailable            Versioning, lifecycle, restore drill
SQS             Managed            Processing backlog           DLQ, age alert, replay tooling
CloudFront      Managed edge       Media delivery impaired      Origin fallback; provider risk
Region           1                  Whole app unavailable        Accepted for 99.9% launch target
Cognito         Managed            Sign-in/API access impaired   Alert; provider dependency accepted
```

```text
Failure                  Detect                    Response
Worker crashes           SQS age and DLQ count     Retry with backoff; idempotent worker
Upload abandoned         Pending age               Expire pending row and orphan S3 object
Duplicate job            Duplicate media version   Conditional DB update; deterministic S3 key
S3 upload replaced       Checksum mismatch          Unique per-attempt object key; verify checksum
Cache/CDN stale after delete  Delete reports       Short private-media TTL; invalidate when needed
Celebrity post overload  Queue age                  Read-time merge for large accounts
```

## 8. SECURITY AND ABUSE

```text
Cognito OIDC tokens; per-object authorization in API; WAF and per-user/IP throttles; short-lived S3 upload and CloudFront URLs; private buckets; content-type, size, checksum and image-dimension checks; EXIF location stripping; report/takedown flow; encryption with KMS; task roles and Secrets Manager; audit logs without tokens or photo URLs.
```

## 9. DEPLOYMENT AND CLOUD MAPPING

| Backend piece | AWS service | Why it fits |
|---|---|---|
| DNS and TLS | Route 53, ACM | Managed DNS and certificates |
| Edge, API protection | CloudFront, AWS WAF | Cache media and filter common abuse |
| API ingress | Application Load Balancer | Routes HTTPS to the API task fleet |
| API and workers | ECS on Fargate | Containers without managing hosts |
| Identity | Amazon Cognito User Pools | Sign-in and JWT tokens; API validates them ([AWS guide](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html)) |
| Metadata | Amazon RDS for PostgreSQL, Multi-AZ | Relational data and indexed feed access |
| Photo originals/variants | Amazon S3 | Durable object storage and lifecycle policies |
| Media delivery | CloudFront with signed URLs | Private delivery while caching at the edge |
| Async work | Amazon SQS + DLQs | Image processing and feed fan-out jobs |
| Secrets and encryption | Secrets Manager, AWS KMS | Managed credentials and keys |
| Logs and alarms | CloudWatch; OpenTelemetry/X-Ray as needed | API, database, queue, and worker visibility |
| Infrastructure | AWS CDK or CloudFormation | Reproducible environments and deploys |

Run one AWS region across three Availability Zones. Put the ALB in public subnets, ECS tasks in private subnets, and database in isolated subnets. Use task IAM roles, security-group allowlists, and VPC endpoints where appropriate. Keep S3 Block Public Access enabled and grant CloudFront origin access only.

Data protection:

| Data | Store and backup | RPO | RTO | Restore check |
|---|---|---:|---:|---|
| Posts, follows, feed | RDS automated backups/PITR; separate-account copy | <=5 min | <=1 h | Restore before launch and quarterly |
| Photos | S3 versioning; cross-account/region copy for critical media | <=1 h | <=4 h | Sample-object restore |
| Queues/cache | Rebuild from database and S3 | Rebuildable | <=1 h | Replay and rebuild drill |
| Infra/config | Versioned IaC in remote repo | 0 | <=2 h | Recreate staging environment |

Use pricing calculator estimates before launch. Main cost drivers are photo storage, image egress, CloudFront requests, RDS instance/storage, Fargate hours, SQS requests, logs, and cross-region backup. Avoid assuming a fixed bill until region, retention, image sizes, and cache hit rate are measured.

Portability: PostgreSQL, containers, and the S3 API are familiar interfaces, but Cognito, CloudFront signing, IAM, and SQS require adapters or replacements on another cloud.

## 10. OPERATIONS

```text
SLI/SLO  API success >=99.9% monthly; feed p95 <300 ms; media errors and upload completion rate
Watch    RDS CPU/connections/replica lag; SQS oldest-message age and DLQ; S3 errors; CDN hit rate
Alert    Error-budget burn, feed latency, sustained queue age, failed media processing, storage growth
Deploy   IaC pipeline; canary API tasks; expand/contract DB migrations; rollback on SLI breach
Runbooks RDS failover, SQS replay, leaked signed URL, media takedown, restore, credential rotation
```

Readiness gates: load-test expected peak plus a 10x burst; rehearse RDS failover and backup restore; verify AWS quotas and regional service availability; test deletion and private-media access; configure queue redrive and alerting.

## 11. CODE SKELETON

```text
backend/
  app/
    identity/       # Cognito JWT verification and user identity
    users/          # profiles and follows (D1, D2)
    posts/          # visibility, delete, idempotency (D2)
    media/          # upload intents and signed delivery URLs (D3)
    feed/           # keyset reads and hybrid fan-out (D4)
    workers/
      process_media.py
      fanout_feed.py
  adapters/
    postgres.py     # RDS PostgreSQL
    s3.py           # S3 upload and variants
    sqs.py          # jobs and DLQs
    cloudfront.py   # signed delivery URLs
  infra/
    app.ts           # CDK: VPC, ALB, ECS, RDS, S3, SQS, CloudFront
```

## 12. EVOLUTION

At 10x, reads become about 690/s peak and originals approach 876 TB over two years before variants. First measure RDS query latency and CDN hit rate. If metadata queries saturate, partition feed tables or move feed pointers to DynamoDB while keeping PostgreSQL as the source for social relationships. If egress dominates, improve thumbnail sizes, cache behavior, and image formats before adding more API compute.

Open questions (defaults used above): should profiles and posts be public by default (assumed private media URLs with API authorization)? Should media retention be two years (assumed)? Is a single-region 99.9% target acceptable (assumed)?
