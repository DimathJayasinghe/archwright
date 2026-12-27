<!-- scenario: S-13 | agent: codex | variant: skill | run: 104
     date: 2026-12-27 | exit: 0 | seconds: 112 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 104, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 112.3, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:59:10Z", "variant": "skill"} -->

Greenfield design · Standard depth · Growth tier · AWS

A modular monolith handles accounts, posts, follows, likes, comments, and feed reads.
Photos upload directly to private S3; CloudFront serves resized media.
Aurora stores product data, while SQS and workers handle media processing and feed fan-out.

Follows: modular monolith, cache-aside where measured, asynchronous work with idempotent consumers, least-privilege IAM, and expand-and-contract schema changes.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type    Requirement                              Target
 F1  func    Create posts and upload photos           Upload starts in < 1 s
 F2  func    Read a chronological home feed           p95 < 250 ms
 F3  func    Follow accounts, like and comment        Writes p95 < 300 ms
 F4  func    Enforce public/private account access    Check access on every read
 N1  avail   API availability                         99.9% per month
 N2  durab   Keep acknowledged posts and photos       RPO <= 5 min
 N3  fresh   Show new posts in follower feeds          p95 < 30 s
 N4  privacy Do not expose private photos              Deny unauthorized access

A1: 1M registered users, 100k daily active users, one AWS region.
A2: Each active user reads 20 photos/day and publishes 0.2 posts/day.
A3: Each post has 2 photos averaging 4 MB original and 0.25 MB thumbnail.
A4: Each author has 200 followers on average; celebrity accounts are handled separately.
A5: 3x daily average is the peak; API fleet capacity is load-tested before launch.
A6: One small team; no requirement for region-loss failover or real-time ranking.

Non-goals: video, direct messages, ads, full-text search, and ML-based feed ranking.
```

## 2. NAPKIN MATH

```text
Feed reads  : 100k x 20 / 86,400 = 23/s average; 69/s peak
              -> API and database are modest; feed latency is the main concern
Posts       : 100k x 0.2 / 86,400 = 0.23/s average; 0.69/s peak
              -> async fan-out can absorb spikes
Fan-out     : 0.23 x 200 = 46 feed rows/s average; about 138/s peak
              -> queue workers can handle ordinary accounts; cap celebrity fan-out
Media/day   : 100k x 20 x 0.25 MB = 500 GB/day delivered
              -> CDN delivery matters more than API bandwidth
Uploads/day : 100k x 0.2 x 2 x 4 MB = 160 GB/day originals
              -> S3 is required; database blobs are a poor fit
Storage/year: 160 GB x 365 = 58 TB originals before lifecycle expiry
              -> retention and media egress are major cost drivers
```

## 3. ARCHITECTURE

```text
 Mobile / web clients
    │ 1 HTTPS API calls; 2 direct signed photo upload
    ▼
 CloudFront ────────────────► S3 private media bucket
    │ 3 API requests                 ▲
    ▼                                │ 4 processed variants
 AWS WAF → ALB → ECS Fargate API     │
                  │       │          │
       5 SQL sync │       └─ 6 enqueue async work
                  ▼                      ▼
          Aurora PostgreSQL         SQS queues
                  ▲                 │          │
                  │                 ▼          ▼
                  │          Media workers  Feed workers
                  │                 │          │
                  └──── 7 SQL writes/reads ────┘
                               │
                         CloudWatch
```

API requests are synchronous through the ALB to the API and Aurora. Upload bytes go directly from the client to S3 using short-lived presigned URLs. S3 events and API events enqueue asynchronous work through SQS. Workers are idempotent because queue delivery can repeat.

Communication map:

```text
Client -> API             sync: auth, metadata, feed, likes, comments
Client -> S3              sync: presigned upload; no API proxying of photo bytes
API -> Aurora             sync: product records and authorization checks
API -> SQS                async: processing and feed fan-out jobs
Workers -> S3             async: validate, resize, and write variants
Workers -> Aurora         sync: idempotent status and feed-row updates
Client -> CloudFront      sync: photo and thumbnail delivery
```

## 4. DATA MODEL AND API

Core tables and access patterns:

```text
users(id PK, handle UNIQUE, visibility, created_at)
follows(follower_id, followed_id, created_at, PK(follower_id, followed_id))
posts(id PK, author_id, caption, status, created_at, deleted_at)
media(id PK, post_id, s3_key, variant, status, width, height)
feed_items(user_id, created_at, post_id, PK(user_id, created_at, post_id))
likes(user_id, post_id, created_at, PK(user_id, post_id))
comments(id PK, post_id, author_id, body, created_at, deleted_at)
```

Indexes: `follows(followed_id, follower_id)`, `posts(author_id, created_at)`,
`feed_items(user_id, created_at DESC)`, and `comments(post_id, created_at)`.
Use UUIDv7 IDs generated by the API. Feed pagination uses an opaque cursor containing
`created_at` and `post_id`, not offsets.

Consistency: post creation, follows, privacy changes, likes, and comments are committed
in Aurora. Feed rows are derived and may lag up to 30 seconds (N3). Feed reads hydrate
posts and re-check current visibility and block state before returning content.

Endpoint cards:

```text
POST /v1/uploads
  Input: media type, byte size, checksum
  Output: upload id, presigned S3 URL, expiry
  Errors: 400 invalid metadata, 413 too large, 429 rate limited

POST /v1/posts
  Input: idempotency key, caption, completed upload ids
  Output: 201 post id and processing status
  Errors: 409 upload not ready, 422 invalid content

GET /v1/feed?cursor=...
  Output: page of visible posts and next cursor
  Errors: 401 unauthenticated, 429 rate limited

PUT /v1/users/{id}/follow
DELETE /v1/users/{id}/follow
POST /v1/posts/{id}/likes
DELETE /v1/posts/{id}/likes
POST /v1/posts/{id}/comments
```

Every write has an idempotency key or a unique constraint. Return problem-details JSON;
use `Retry-After` for 429 responses. Never accept an owner ID or visibility field from
the client when the authenticated identity should determine it.

## 5. REQUEST FLOWS

Photo post:

```text
Client        API         Aurora        S3          SQS       Media worker
  │─ upload ─▶│             │            │            │             │
  │◀─ signed URL            │            │            │             │
  │──────────────────── PUT photo ──────▶│            │             │
  │─ create post ─▶│─ verify upload ───▶│            │             │
  │                 │─ save pending ────▶│            │             │
  │                 │─ enqueue process ──────────────▶│             │
  │◀─ 201 pending ──│             │            │            │             │
  │                 │             │◀─ event ───│─────────────▶│
  │                 │             │            │ resize/write variants
```

Feed read:

```text
Client          API             Aurora          CloudFront
  │─ GET feed ──▶│                 │                 │
  │               │─ page ids and visible posts ───▶│
  │               │◀─ authorized page ──────────────│
  │◀─ posts + media URLs ─────────│                 │
  │──────────────────────────────────── fetch media ▶│
  │◀────────────────────────────────── image bytes ──│
```

Fan-out: API writes a post and an outbox event in one Aurora transaction. A publisher
sends the event to SQS. Feed workers insert follower feed rows with conflict-safe writes.
A reconciliation job can republish unprocessed outbox rows.

## 6. DECISIONS

```text
D1  Modular monolith on ECS Fargate
    Context   : one small team and related product features (A6)
    Options   : (a) split services now  (b) one modular API plus workers
    Chosen    : (b)
    Because   : 0.23 posts/s average (A2) does not justify independent service operations
    Gave up   : independent deployment and scaling for each product feature
    Revisit if: a team boundary or a measured scaling bottleneck requires a split

D2  Aurora PostgreSQL for product data
    Context   : follows, posts, privacy checks, likes, comments, and feed queries (F1-F4)
    Options   : (a) Aurora PostgreSQL  (b) DynamoDB for all records
    Chosen    : (a)
    Because   : access patterns include relational follower queries and transactional writes
    Gave up   : some horizontal write scaling and schema-free flexibility
    Revisit if: measured database limits remain after indexing and read scaling

D3  Direct upload to S3 and CDN delivery
    Context   : 160 GB/day of originals and 500 GB/day of thumbnail delivery (A2-A3)
    Options   : (a) API proxies files  (b) signed S3 upload and CloudFront delivery
    Chosen    : (b)
    Because   : media bytes dwarf API traffic; S3 keeps them off the API fleet
    Gave up   : simpler single-request upload handling; orphan cleanup is required
    Revisit if: video or resumable uploads require a dedicated upload workflow

D4  SQS workers and hybrid feed fan-out
    Context   : 46 feed rows/s average plus celebrity outliers (A2, A4)
    Options   : (a) build feeds on every read  (b) fan out all posts  (c) hybrid
    Chosen    : (c)
    Because   : ordinary fan-out is modest, but one huge account can create unbounded work
    Gave up   : merge logic for celebrity posts and eventual feed freshness
    Revisit if: feed freshness misses 30 seconds or worker cost dominates feed reads
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component       Copies    Zones      Failover             Tested      SPOF?  Fix or accepted risk
DNS             managed   global     provider             n/a         no
CloudFront/WAF  managed   global     provider             n/a         no
ALB             managed   3          provider             n/a         no
API             3+        3          health checks        kill test   no
Aurora          primary+  3          managed promotion    drill       no
                standby
S3              managed   regional   provider durability  restore     no
SQS             managed   regional   provider             n/a         no
Region          1         -          restore elsewhere    not tested  yes    accepted by N1
```

Failure and edge cases:

```text
#  Component / case           Failure or case             Effect             Detect / mitigate
1  Aurora                     zone loss or slow query      API errors         failover, timeout,
                                                                            indexes, alarms
2  SQS                        backlog or duplicate event   late/duplicate     age alarm; idempotent
                                                          work              worker and DLQ
3  S3                         invalid or partial upload    bad media          checksum, size/type
                                                                            validation, quarantine
4  Feed worker                crash after insert           duplicate feed     unique key; safe retry
5  Privacy change             stale feed row               private leak       re-check visibility
                                                                            before returning media
6  API                        bad release or overload      errors/latency     canary, rollback,
                                                                            rate limits
7  CloudFront                 stale deleted photo          deleted media      short signed URL TTL;
                                                                            invalidate when needed
8  Celebrity post             excessive follower count     queue spike        skip fan-out above
                                                                            threshold; merge on read
```

Residual risk: region loss interrupts service; cross-region recovery is outside N1 and A6.
E1: duplicate S3/SQS events are safe because media work and feed inserts are idempotent.
E2: deleting a post hides it at read time immediately; object deletion is asynchronous.

## 8. SECURITY AND ABUSE

```text
Threat boundary                 Control
Public API and bots             Cognito/OIDC tokens, WAF rules, per-user/IP limits
Unauthorized private reads      Server-side follow/block checks on every feed and media grant
Malicious uploads               MIME sniff, size/checksum validation, malware scan, quarantine
Leaked media URLs               Short-lived signed delivery, private S3, no public bucket access
Compromised workload            Task roles scoped by bucket, queue, and database permissions
Sensitive location metadata     Strip EXIF GPS during image processing; define retention policy
```

## 9. DEPLOYMENT AND CLOUD MAPPING

AWS mapping:

```text
Role                         AWS service
DNS                          Route 53
Edge delivery and caching    CloudFront
Web filtering                AWS WAF
API load balancing           Application Load Balancer
API and workers              ECS on Fargate, in private subnets
Authentication               Amazon Cognito or an existing OIDC provider
Relational data              Aurora PostgreSQL, Multi-AZ
Photo originals and variants S3, Block Public Access enabled
Async work                   SQS standard queues plus dead-letter queues
Image processing             ECS worker tasks; Lambda only for small glue tasks
Secrets and encryption       Secrets Manager and KMS
Metrics, logs, alarms        CloudWatch; OpenTelemetry traces
```

Deployment: one region across three AZs. Public subnets contain the ALB; ECS tasks and
Aurora stay private. Use task IAM roles, security-group allow rules, and VPC endpoints
where they reduce NAT traffic. Infrastructure is managed as code. Separate production
and non-production accounts; centralize audit logs.

Data protection:

```text
Data class       Store       Backup                         Places           RPO    RTO   Tested
Posts/users      Aurora      PITR + daily encrypted export   3 AZ + vault     5 min  1 h   restore drill
Photos           S3          versioning + replication/export source + vault   1 h    4 h   sample restore
Feed rows        Aurora      rebuild from posts/follows      primary          rebuild 4 h rebuild
Config           Git + IaC   remote repository               2 remotes        0      2 h   rebuild
Secrets/keys     AWS managed rotation and recovery plan      account + vault  0      1 h   rotation drill
```

Keep an immutable backup in a separate account and protect its encryption keys. Prices,
quotas, regional availability, and service SLAs change; verify them with AWS documentation
and the AWS Pricing Calculator. Main cost drivers are photo egress, S3 storage and requests,
Aurora capacity, Fargate hours, CloudFront requests, NAT processing, and logs.

## 10. OPERATIONS

```text
SLI/SLO   API success >= 99.9% monthly; feed p95 < 250 ms; processing p95 < 30 s
Watch     Aurora connections/latency, SQS oldest-message age, upload failures,
          CloudFront cache hit ratio, media egress, feed fan-out rate
Alert     Error-budget burn, queue age over freshness target, DB saturation, cost anomaly
Rollout   Canary API tasks; expand-and-contract migrations; rollback on SLI breach
Runbooks  Aurora failover, queue/DLQ replay, leaked media URL, bad image processor release
```

## 11. CODE SKELETON

TypeScript, framework-neutral:

```text
src/
  api/                 routes, auth middleware, request validation
  domain/              post, follow, visibility rules
  adapters/             Aurora, S3, SQS implementations
  workers/              media processing, feed fan-out, outbox publisher
```

```typescript
interface PostStore {
  createPending(input: NewPost, idempotencyKey: string): Promise<Post>;
  visibleFeed(userId: string, cursor?: FeedCursor): Promise<Post[]>;
}

interface MediaStore {
  createUpload(userId: string, type: string, bytes: number): Promise<SignedUpload>;
}

async function createPost(
  userId: string,
  input: CreatePostInput,
  idempotencyKey: string,
  posts: PostStore,
): Promise<Post> {
  validateCaption(input.caption);
  // One transaction writes post and outbox event; unique idempotency key (D4).
  return posts.createPending({ ...input, authorId: userId }, idempotencyKey);
}

async function readFeed(
  viewerId: string,
  cursor: FeedCursor | undefined,
  posts: PostStore,
): Promise<Post[]> {
  // Query joins current visibility/block state to avoid stale-feed disclosure (N4).
  return posts.visibleFeed(viewerId, cursor);
}
```

Key constraints: unique `(user_id, post_id)` likes, unique `(follower_id, followed_id)`
follows, and a unique idempotency key for post creation. Omitted: framework wiring,
migrations, image codec choice, and token verification configuration.

## 12. EVOLUTION

At 10x active users, fan-out and Aurora write capacity are the first likely pressure points.
Measure queue age and database saturation; then partition feed storage by user or move the
derived feed to DynamoDB if the access pattern and costs support it. Add a second region only
when a region-level RPO/RTO requirement justifies replication and operational complexity.

Open questions for the owner:

- Should private accounts require approval before follow requests become active?
- What are the photo retention and account-deletion rules?
- Is video or resumable upload support expected soon?
