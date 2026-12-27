<!-- scenario: S-13 | agent: codex | variant: skill | run: 108
     date: 2026-12-27 | exit: 0 | seconds: 88 | skill: 7307e12
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 108, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 88.2, "skill_src": "skills/archwright", "skill_tree_sha256": "d399308ec4f846c3b13bfda76c26048d4e21610f10c886fd454e229625b2d3a5", "skill_version": "7307e12", "timestamp_utc": "2026-12-27T12:02:54Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard. Scale tier: small launch to early growth.
Platform: AWS.

Summary:
- A stateless API owns accounts, posts, follows, comments, and feed reads.
- Photos upload directly to private S3; a queue drives validation and image renditions.
- One AWS Region across three Availability Zones; revisit multi-region if the recovery target
  or user latency requirements demand it.

Follows: C4 container view, Twelve-Factor App, REST/HTTP semantics (RFC 9110), problem details
(RFC 9457), cache-aside, at-least-once delivery with idempotent consumers, SLOs, and AWS
Well-Architected principles.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type   Requirement                            Target or measure
F1  func   Create account, post photos, follow,   Upload status visible within 2 min
            comment, and browse a home feed
F2  func   Upload photos and view renditions      Up to 10 photos/post; 20 MB/photo
F3  func   Report posts and delete own content    Delete media within 15 min
N1  avail  Feed and post API availability         99.9% monthly
N2  perf   Feed API latency                       p95 < 300 ms, excluding image transfer
N3  durab  Acknowledged metadata writes           RPO <= 5 min; restore within 4 h
N4  secur  Private-by-default upload and access   Every read checks owner or visibility
A1  scale  50,000 daily active users; 10 feed     Peak is 3x average
            reads and 2 photo uploads per user/day
A2  media  Average original photo is 4 MB; keep   Retain originals and generated renditions
            originals plus 3 renditions
A3  team   One small product team; no compliance  One deployable API and worker codebase
            or multi-region requirement supplied
```

Non-goals: video, direct messages, live updates, full text search, and public discovery ranking.
Privacy and retention requirements need confirmation before launch.

## 2. NAPKIN MATH

```text
feed reads/day : 50,000 x 10 = 500,000
average reads  : 500,000 / 86,400 = 5.8/s; peak = 5.8 x 3 = 17.4/s
photo uploads  : 50,000 x 2 = 100,000/day; peak = 100,000 / 86,400 x 3 = 3.5/s
raw storage    : 100,000 x 4 MB x 30 days = 12 TB/month
stored media   : 12 TB x 4 (original + 3 renditions) = 48 TB/month
egress bound   : 500,000 x 10 photos x 0.5 MB = 2.5 TB/day, before CDN caching
```

The read estimate assumes every feed read returns ten images at 0.5 MB each. It is a deliberately
simple upper bound; actual page sizes, rendition sizes, and cache hit rate should be measured.
Media storage and egress dominate this estimate, so S3 lifecycle rules, rendition sizing, and
CloudFront caching matter more than database sharding. At 10x traffic, measure feed query latency
and database connections before adding a separate feed store.

## 3. ARCHITECTURE

```text
Mobile / web clients
    │ 1 HTTPS API calls; 2 upload/download bytes
    ▼
Route 53 -> CloudFront + WAF
    ├── /api/* -> Application Load Balancer
    │                │ 3
    │                ▼
    │        ECS Fargate API tasks (private subnets, 3 AZs)
    │           ├── 4 metadata and feed queries -> Aurora PostgreSQL
    │           ├── 5 issue short-lived upload URL -> S3
    │           └── 6 enqueue processing request -> SQS
    │
    └── media path -> private S3 origin (CloudFront Origin Access Control)

S3 upload event -> SQS -> ECS Fargate media worker
                                  ├── validate / scan / resize -> S3 renditions
                                  └── update post media status -> Aurora PostgreSQL

Cognito: sign-in tokens
Secrets Manager + KMS: secrets and encryption keys
CloudWatch + OpenTelemetry: logs, metrics, traces
```

Communication map: API-to-database is synchronous; upload bytes bypass the API; media processing
is asynchronous. Feed queries use keyset pagination and indexed follow/post records. S3 events
and SQS are at-least-once, so workers deduplicate by object key and processing version.

## 4. DATA MODEL AND API

```text
users(id UUIDv7, handle UNIQUE, created_at, status)
follows(follower_id, followed_id, created_at, UNIQUE(follower_id, followed_id))
posts(id UUIDv7, owner_id, caption, visibility, created_at, deleted_at)
media(id UUIDv7, post_id, s3_key, checksum, status, width, height)
comments(id UUIDv7, post_id, owner_id, body, created_at, deleted_at)
reports(id UUIDv7, reporter_id, post_id, reason, status, created_at)

Indexes:
  posts(owner_id, created_at DESC, id DESC)
  follows(follower_id, followed_id)
  comments(post_id, created_at, id)
Feed: read followed user IDs, then fetch visible posts by cursor; cap page at 30.
```

Metadata stays in Aurora PostgreSQL. S3 keys are opaque and never treated as authorization.
Private media is served through short-lived CloudFront signed URLs after API authorization.
Public media may use long-lived cache headers with versioned object keys.

```text
POST   /v1/posts                 create post; Idempotency-Key required
POST   /v1/posts/{id}/uploads    issue upload URL for declared size/type
POST   /v1/posts/{id}/complete   confirm upload; processing is asynchronous
GET    /v1/feed?cursor=...       home feed, max 30 posts
GET    /v1/posts/{id}            read after visibility check
POST   /v1/posts/{id}/comments   add comment; Idempotency-Key required
DELETE /v1/posts/{id}            owner delete; idempotent
POST   /v1/reports               report content
Errors: RFC 9457 problem details; 401/403/404/409/413/429 as applicable.
```

## 5. REQUEST FLOWS

Photo upload and processing:

```text
Client          API             Aurora          S3             SQS         Worker
  │─ 1 create ─▶│                 │              │               │             │
  │             │─ 2 post row ──▶│              │               │             │
  │             │◀─ post id ─────│              │               │             │
  │◀─ 3 signed upload URL ───────│              │               │             │
  │─ 4 PUT bytes to S3 ────────────────────────▶│               │             │
  │             │                 │              │─ 5 event ───▶│             │
  │             │                 │              │               │─ 6 process ▶│
  │             │                 │◀─ 7 status ────────────────────────────────│
  │─ 8 poll post status ─────────▶│              │               │             │
```

Feed read:

```text
Client          API             Aurora          CloudFront / S3
  │─ GET feed ─▶│                 │                    │
  │             │─ auth + query ─▶│                    │
  │             │◀─ page + keys ──│                    │
  │◀─ posts + short-lived media URLs ─────────────────│
  │─ image request ───────────────────────────────────▶│
```

Uploads remain `pending` until the worker validates the file and writes renditions. A client
retry reuses the same idempotency key; duplicate S3 events do not create duplicate renditions.

## 6. DECISIONS

```text
D1  Metadata store
    Context   : social relationships and post metadata need indexed queries (F1, N2)
    Options   : (a) DynamoDB access-pattern model  (b) Aurora PostgreSQL
    Chosen    : (b)
    Because   : A1 estimates 17.4 peak feed reads/s; relational joins and constraints fit.
    Gave up   : Database operations and connection management are more involved than key-value.
    Revisit if: feed query load or write contention exceeds one tuned database's capacity.

D2  Media pipeline
    Context   : photo bytes and resizing should not occupy API request workers (F2)
    Options   : (a) API handles bytes and resize  (b) S3 direct upload plus SQS worker
    Chosen    : (b)
    Because   : A1/A2 imply 100,000 uploads/day and 12 TB/month of original bytes.
    Gave up   : Adds asynchronous status, retries, queue monitoring, and orphan cleanup.
    Revisit if: processing delay exceeds the 2-minute target after worker scaling.

D3  Hosting model
    Context   : a small team needs a clear API and worker boundary (A3, N1)
    Options   : (a) Lambda functions  (b) ECS Fargate containers
    Chosen    : (b)
    Because   : API and image workers share a containerized application model and long-running
                image processing can be capacity-managed independently.
    Gave up   : Tasks run continuously and require container rollout and capacity tuning.
    Revisit if: measured idle time and burstiness make request-based compute cheaper to operate.
```

## 7. FAILURE MODES

```text
Component        Copies / zones  Failure behavior             SPOF?  Mitigation or accepted risk
API tasks        2+ / 3 AZ       ALB removes unhealthy tasks   no     deploy and kill-task exercise
Aurora           Multi-AZ        managed failover; reconnect   no     failover and restore drill
S3 / CloudFront  managed         retry; cached objects serve   no     origin access and cache check
SQS              managed         backlog delays processing     no     age alarm, DLQ, replay tool
Worker           2+ / 3 AZ       queue retries                 no     idempotent processing
Cognito          managed         sign-in may fail               yes    accepted dependency; monitor
AWS Region       1               regional outage stops writes  yes    accepted for N1; restore elsewhere
Deploy pipeline  1               deploys pause                   yes    documented manual rollback
```

```text
Failure                  User impact                     Response
Aurora failover          API errors while reconnecting    bounded retries; alert on write errors
Queue or worker backlog  new posts remain processing      scale worker; alert on oldest message age
Bad or oversized upload  post processing fails            reject by content, size, and pixel limits
S3 event duplication     repeated work                    idempotency key per object/version
Feed query overload      slower feed reads                cap page size; shed nonessential endpoints
Delete during processing deleted media may reappear       tombstone first; worker checks post state
```

Accepted risk: a region-wide failure interrupts the service. A second region needs explicit failover,
replication, and conflict handling, and is not assumed by N1.

## 8. SECURITY AND ABUSE

```text
Threat                    Control
Account takeover          Cognito OIDC; short-lived access tokens; refresh-token rotation
Cross-user media access   server-side visibility checks before signed URL issuance
Malicious upload          size/type/pixel caps; inspect content; malware scan; strip EXIF
Spam and scraping         WAF rules; per-account/IP limits; reporting and takedown path
Data exposure             private S3; least-privilege task roles; TLS; KMS encryption
SSRF via image URL        no remote URL fetch in v1; block private ranges if added later
```

## 9. DEPLOYMENT AND CLOUD MAPPING

One AWS Region, three AZs. Public subnets contain the ALB; ECS tasks and database use private
subnets. Use VPC endpoints where supported to reduce NAT dependence. Separate production and
non-production AWS accounts; use IAM roles and federation, not static access keys.

```text
Role                 AWS service
DNS                  Route 53
CDN and edge rules   CloudFront + AWS WAF
API ingress          Application Load Balancer
API and workers      ECS on Fargate
Relational metadata  Aurora PostgreSQL, Multi-AZ
Originals/renditions S3 with Block Public Access and lifecycle rules
Async processing     SQS + dead-letter queue
Authentication       Amazon Cognito
Secrets and keys     Secrets Manager + AWS KMS
Metrics and logs     CloudWatch; OpenTelemetry instrumentation
Infrastructure       AWS CDK or Terraform; CI deploys immutable images
```

Data protection:

```text
Data class      Store     Backup                         RPO      RTO     Test
Metadata        Aurora    PITR + encrypted cross-account  <=5 min  <=4 h   restore drill
                           backup copy
Media           S3        versioning + cross-account      <=1 h    <=4 h   sample restore
                           protected copy
Config          Git/IaC   two remotes + image registry    0        <=2 h   rebuild
Secrets/keys    AWS       replicated secrets; protected   0        <=4 h   rotation drill
                         KMS recovery plan
```

Use S3 lifecycle policies for abandoned uploads and obsolete renditions. Estimate cost with the AWS
Pricing Calculator; likely drivers are S3 storage, CloudFront data transfer, database capacity,
worker CPU, logs, and NAT traffic. Verify current regional service availability, quotas, failover
behavior, and pricing against AWS documentation before launch.

## 10. OPERATIONS

```text
SLI/SLO   : successful API requests >= 99.9% monthly; feed p95 < 300 ms
Alert     : fast error-budget burn; database connections/latency; SQS oldest-message age
Watch     : upload completion, processing duration, CDN hit ratio, storage growth, 4xx/5xx
Tracing   : OpenTelemetry trace IDs across API, queue, worker, and database calls
Rollout   : canary API tasks; rollback on SLI regression; expand-contract DB migrations
Runbooks  : Aurora failover, queue replay, stuck upload, media takedown, credential rotation
```

## 11. CODE SKELETON

Framework-neutral Python; ports isolate AWS adapters. Tags refer to decisions in section 6.

```text
src/
  app/
    posts.py          # create, visibility checks, idempotency (D1)
    feed.py           # cursor pagination, bounded query
    uploads.py        # short-lived signed upload URL; no byte proxying (D2)
    moderation.py     # reports, tombstones, deletion workflow
  ports/
    repository.py     # metadata transaction and feed query interfaces (D1)
    object_store.py   # sign_put, sign_get, delete_object (D2)
    jobs.py           # enqueue, acknowledge, dead-letter (D2)
  adapters/aws/
    aurora.py
    s3.py
    sqs.py
    identity.py
  worker/
    process_media.py  # validate, resize, write renditions, update status (D2)
  deploy/
    infrastructure.ts # VPC, ALB, ECS, Aurora, S3, SQS, IAM (D3)
```

## 12. EVOLUTION

At 10x, A1 becomes 174 peak feed reads/s and 35 peak uploads/s. First measure Aurora query
latency, connection saturation, queue age, and CDN cache hit ratio. Add targeted indexes and read
capacity before splitting the feed path. If feed joins become the bottleneck, build a per-user
materialized feed projection asynchronously and accept a stated freshness delay. Revisit regional
replication only if regional recovery or latency becomes a requirement.

Open questions: should accounts or posts support private audiences and follower approval? What are
the required deletion and retention rules? Is the launch target a particular AWS Region?
