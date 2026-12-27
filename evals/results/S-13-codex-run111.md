<!-- scenario: S-13 | agent: codex | variant: skill | run: 111
     date: 2026-12-27 | exit: 0 | seconds: 100 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 111, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 100.0, "skill_src": "external", "skill_tree_sha256": "88a58dc3a89c536f829be4277699983b452e715e094191f4f8cc2080ec528463", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:55:24Z", "variant": "skill"} -->

Mode: **Greenfield design** · Depth: standard · Platform: AWS

- **Shape:** a modular monolith for the API, with asynchronous image processing.
- **Main path:** clients upload directly to private S3; the API stores ownership and post metadata.
- **Scale assumption:** 100,000 daily active users. Revisit the feed and storage choices as usage grows.

Follows: modular monolith, presigned uploads, queue-backed image processing, CDN delivery, keyset
pagination, least-privilege IAM, and expand-and-contract migrations.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type    Requirement                                      Target
F1  func    Sign up, follow users, create and view posts       API p95 < 300 ms
F2  func    Upload and serve photos                            Upload direct to object storage
F3  func    Home feed, likes, comments, report content         Feed page p95 < 500 ms
N1  avail   Core API and feed                                    99.9% monthly
N2  durab   Preserve completed uploads and post metadata         RPO <= 15 min
N3  privacy Private posts and account deletion                   Enforce per object; purge copies

A1  scale   100,000 DAU; 1 photo upload and 20 photo views/user/day
A2  media   3 MB average original; 0.4 MB delivered derivative
A3  shape   Peak is 3x daily average; 30-day month, 365-day year
A4  team    One product team; no existing AWS stack or language constraint
```

Non-goals: video, real-time chat, ads, recommendation ML, multi-region active-active.

## 2. NAPKIN MATH

```text
Uploads/day : 100,000 x 1 = 100,000; / 86,400 = 1.16/s; peak x 3 = 3.5/s
Views/day   : 100,000 x 20 = 2,000,000; / 86,400 = 23/s; peak x 3 = 69/s
Storage     : 100,000 x 365 x 3 MB = 109.5 TB originals/year
              derivatives and metadata add roughly 50% -> about 165 TB/year
Egress      : 2,000,000 x 0.4 MB = 800,000 MB/day; about 9.3 MB/s average
              peak x 3 = about 28 MB/s, or 0.22 Gbit/s
```

The API does not carry photo bytes. S3 and CloudFront handle media throughput; metadata reads,
feed fan-out, and bandwidth cost are the likely pressure points.

## 3. ARCHITECTURE

```text
 Mobile / web client
    │ 1 HTTPS API calls; 2 direct upload; 5 media reads
    ▼
 CloudFront ── WAF ── API Gateway ── Lambda API (modular monolith)
    │                              │
    │ 5                            ├── 3 DynamoDB metadata and feed indexes
    ▼                              ├── 4 SQS jobs + DLQ
 Private S3 originals/derivatives   └── Cognito auth; JWT checked at API
    ▲                                      │
    └──── 2 presigned PUT                  ▼
         6 S3 event ── SQS ── Lambda image worker ── S3 derivatives
                                      └── update post status in DynamoDB
```

Communication map: 1 and 3 are synchronous HTTPS/API calls, with bounded request timeouts. 2 is a
short-lived presigned S3 PUT. 4 and 6 are asynchronous; consumers deduplicate by job or object key,
retry transient errors, then send poison messages to the DLQ. 5 is CDN delivery of authorized
objects. Use private CloudFront access for private media; public posts may use a cacheable derivative.

## 4. DATA MODEL AND API

Access patterns determine the keys:

```text
User(user_id, handle, profile, visibility, created_at)
Follow(follower_id, followed_id, created_at)       PK follower_id, SK followed_id
Post(post_id, owner_id, caption, created_at, status, visibility, object_keys)
Feed(user_id, created_at#post_id, owner_id, post_id) per-user timeline index
Like(post_id, user_id, created_at)                  PK post_id, SK user_id
Comment(post_id, created_at#comment_id, user_id, body)
Media(object_key, post_id, owner_id, state, checksum, dimensions)
```

Use DynamoDB tables/indexes for these access patterns, with cursor pagination. Feed pages are
eventually consistent; ownership, visibility checks, and post status are authoritative metadata
reads. Enforce unique likes with conditional writes. Keep large media out of DynamoDB.

```text
POST   /uploads                    -> pending post + short-lived upload URL
POST   /posts/{id}/complete        -> verify object, enqueue processing, return 202
GET    /feed?cursor=...            -> ordered page + media URLs
GET    /users/{id}/posts?cursor=...-> profile posts
POST   /posts/{id}/likes           -> conditional create; idempotent retry
DELETE /posts/{id}/likes           -> idempotent remove
POST   /posts/{id}/comments        -> comment
POST   /posts/{id}/reports         -> moderation queue item
DELETE /me                         -> start deletion workflow
```

`POST /uploads` reserves a server-generated object key and records `pending`. Completion verifies
object existence, size, and checksum before transitioning to `processing`. Only the worker marks it
`ready`. Treat client MIME type as untrusted.

## 5. REQUEST FLOWS

Upload and publish:

```text
Client          API/Lambda      DynamoDB       S3         SQS       Image worker
  │ POST upload     │              │            │           │             │
  │────────────────▶│ create       │            │           │             │
  │                 │─────────────▶│ pending    │           │             │
  │◀──────────── presigned PUT URL │            │           │             │
  │ PUT photo ────────────────────────────────▶│            │             │
  │ POST complete  │ HEAD/verify  │            │           │             │
  │────────────────▶│─────────────▶│ processing │           │             │
  │                 │───────────── enqueue ────────────────▶│             │
  │◀──── 202        │              │            │           │             │
  │                 │              │            │           │ process     │
  │                 │              │◀────────────── ready ────────────────│
```

Feed read:

```text
Client       API/Lambda       DynamoDB         CloudFront/S3
  │ GET feed     │               │                   │
  │─────────────▶│ page by cursor│                   │
  │              │──────────────▶│                   │
  │              │◀──────────────│ posts + keys      │
  │              │ check visibility; return media URLs
  │◀─────────────│                                   │
  │ GET image ───────────────────────────────────────▶│
```

## 6. DECISIONS

```text
D1  API runtime and architecture
    Context   : A4, F1, N1; domain and team are small enough for one deploy
    Options   : (a) modular monolith on Lambda  (b) microservices on EKS
    Chosen    : (a)
    Because   : A1 gives about 3.5 peak uploads/s and 69 peak views/s; no independent
                team or scaling boundary currently justifies service separation
    Gave up   : Lambda runtime constraints and tighter AWS coupling
    Revisit if: one module needs a separate release cadence or sustained high utilization

D2  Media upload and delivery
    Context   : F2, A2; media accounts for about 165 TB/year including derivatives
    Options   : (a) send bytes through API  (b) presigned S3 upload + CloudFront delivery
    Chosen    : (b)
    Because   : direct uploads keep multi-megabyte bodies out of the API fleet
    Gave up   : a multi-step upload state machine and orphan cleanup
    Revisit if: media becomes mostly private or video; review signed delivery and transcoding

D3  Metadata and feed storage
    Context   : F1, F3, A1; feed is ordered per-user and may be slightly stale
    Options   : (a) relational database  (b) DynamoDB access-pattern tables and indexes
    Chosen    : (b)
    Because   : current reads are key and cursor lookups; feed freshness can be eventual
    Gave up   : ad hoc joins and easy relational reporting
    Revisit if: product requires multi-entity transactions or complex queries

D4  Feed construction
    Context   : F3, A1; 2M views/day with unknown follower distribution
    Options   : (a) fan-out on read  (b) fan-out on write for every follower
    Chosen    : hybrid: fan-out on write for ordinary accounts; read celebrity posts on demand
    Because   : it avoids scanning every followed user's posts on each feed request while bounding
                writes from exceptionally large accounts
    Gave up   : duplicate feed entries and eventual consistency; dedupe by post ID
    Revisit if: feed assembly p95 exceeds 300 ms or fan-out backlog exceeds 5 minutes
```

## 7. FAILURE MODES

Single point of failure pass:

```text
Component       Copies/Zones  Failover                  Tested          SPOF?  Handling
CloudFront/WAF  managed       AWS service                provider       no
API/Lambda      managed       retry and scale            load/fault test no
DynamoDB        managed       regional service           restore drill   no*
S3              managed       regional service           restore drill   no*
SQS             managed       durable queue              DLQ drill       no*
Region          1             restore to another region  not yet         yes    accept N1
Cognito         1 provider    token refresh/recovery     auth drill      yes    accept N1
```

`*` Regional service failures remain a shared regional risk; these rows do not promise regional
survival. Add a second-region recovery plan if the availability target or recovery requirement
demands it.

```text
Failure                       Effect                         Mitigation
S3 upload succeeds, API dies   orphan object                  lifecycle cleanup by pending state
Worker retries or duplicates   duplicate derivatives          deterministic keys; idempotent worker
Bad or oversized image         resource exhaustion             size limits; inspect real file; isolate worker
DynamoDB throttles             feed/API errors                 alarms, backoff with jitter, load test keys
SQS backlog or poison message  delayed publication             DLQ, redrive tooling, queue-age alarm
CloudFront stale/private item  deleted media remains visible   short private TTL; invalidate on takedown
Hot celebrity feed             slow feed or hot partition      hybrid fan-out; cache and load-test
```

Edge cases: **E1** duplicate upload-complete calls return the same post state; **E2** a user can
delete a post while processing is queued, so the worker checks current state before publishing;
**E3** deletion removes originals, derivatives, feed entries, and caches, while backup expiry follows
the documented retention policy.

## 8. SECURITY AND ABUSE

Cognito authenticates; API checks ownership and visibility on every operation. Keep S3 private with
Block Public Access, short-lived presigned URLs, least-privilege IAM roles, encryption, upload
size/type checks, malware and image validation, EXIF location stripping, rate limits, WAF rules,
reporting/takedown workflow, and audited deletion. Never trust client-supplied owner IDs or MIME
types.

## 9. DEPLOYMENT AND CLOUD MAPPING

AWS mapping:

```text
Role                  AWS service
DNS and TLS           Route 53 + ACM
Edge and API shield   CloudFront + AWS WAF
Authentication        Amazon Cognito User Pools
API ingress           Amazon API Gateway
Modular API runtime   AWS Lambda
Metadata and indexes  Amazon DynamoDB
Photo object storage  Amazon S3, private buckets
Media delivery        Amazon CloudFront with private origin access
Async work            Amazon SQS + dead-letter queues
Image processing      AWS Lambda workers; use ECS if processing exceeds Lambda fit
Secrets and keys      AWS Secrets Manager + AWS KMS
Metrics and logs      Amazon CloudWatch + X-Ray or OpenTelemetry
Infrastructure        AWS CDK or Terraform; separate dev/stage/prod accounts
```

Use multiple Availability Zones for the regional service configuration where applicable, private
service access through VPC endpoints when Lambda is attached to a VPC, and workload roles rather
than stored credentials. Keep the first release in one region; multi-region writes add conflict and
feed-reconciliation work.

Cost drivers: photo egress, S3 storage and requests, CloudFront delivery, DynamoDB reads/writes,
Lambda duration, and logs. Estimate with the AWS Pricing Calculator after choosing region, retention,
and cache hit rate; verify quotas and current service behavior before launch. AWS documents
[presigned S3 uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
and [CloudFront private content](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-overview.html).

```text
Data class       Store          Backup/recovery              RPO       RTO      Test
Posts and users  DynamoDB       PITR + cross-account export  <= 15 min  4 h      restore drill
Photos           S3             versioning + separate-account <= 1 h    8 h      sample restore
                               protected copy
Config           IaC repository versioned remote              0         2 h      rebuild
```

## 10. OPERATIONS

```text
SLIs       : API success and latency; feed latency; upload completion; image-ready delay
SLOs       : N1 99.9% monthly; F1 p95 < 300 ms; F3 p95 < 500 ms
Alerts     : error-budget burn, queue age, DLQ count, DynamoDB throttles, S3 errors,
             media-ready delay, storage growth, CloudFront 5xx and egress
Rollout    : staged deploy; canary API and worker; expand-and-contract table changes;
             automatic rollback on error or latency regression
Runbooks   : queue redrive, stuck upload cleanup, takedown/deletion, restore and key rotation
```

## 11. CODE SKELETON

```text
src/
  api/                 routes, auth context, validation                 [D1]
  users/               profiles and follows                             [D1,D3]
  posts/               post lifecycle and visibility rules              [D2,D3]
  feed/                fan-out and cursor pagination                    [D3,D4]
  media/               presigned URLs, completion, cleanup              [D2]
  moderation/          reports and takedown                             [D1]
  adapters/
    dynamodb/          repositories and conditional writes              [D3]
    s3/                upload validation and media keys                 [D2]
    sqs/               idempotent job publisher and consumer             [D2,D4]
  workers/
    image_processor/   validate, strip EXIF, resize, publish ready       [D2]
infra/
  accounts/            environment and IAM baseline
  app/                 API, tables, buckets, queues, alarms
```

## 12. EVOLUTION

At 10x, A1 implies 35 peak uploads/s, 690 peak views/s, about 1.1 PB/year of originals, and
roughly 93 MB/s average media egress if usage ratios hold. First revisit egress cost, DynamoDB key
hotspots, and feed fan-out backlog; shard celebrity feeds and consider dedicated media processing
workers. Add regional disaster recovery only when the required RTO or availability target needs it.

Open questions (defaults used above): should posts be private by default (assumed public unless
account is private)? What region and data residency constraints apply (assumed one AWS region)?
How many followers can a popular account have (assumed skewed enough to need hybrid feed fan-out)?

**Deployment boundary:** this is the AWS design and mapping; I have not deployed it because no AWS
account or credentials were supplied.
