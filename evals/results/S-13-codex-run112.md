<!-- scenario: S-13 | agent: codex | variant: skill | run: 112
     date: 2026-12-27 | exit: 0 | seconds: 116 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 112, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 116.1, "skill_src": "external", "skill_tree_sha256": "88a58dc3a89c536f829be4277699983b452e715e094191f4f8cc2080ec528463", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:57:21Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard. Scale tier: growth (assumed).
Platform: AWS, one region across three Availability Zones.
All figures below are planning assumptions, not measurements.

SUMMARY

- A photo-sharing backend with direct-to-S3 uploads, asynchronous image processing,
  and a personalized feed.
- Start as a modular monolith on ECS Fargate; use managed AWS services for storage,
  delivery, identity, and background work.
- The main trade-offs are relational data versus NoSQL and feed freshness versus
  write amplification (D1, D2).

Follows: modular monolith, cache-aside where needed, transactional outbox, keyset
pagination, presigned uploads, and expand-and-contract database changes.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type    Requirement                         Target or measure
 F1  func    Sign in and manage profiles         OIDC; authorize every object
 F2  func    Upload, process, and view photos     Original plus resized variants
 F3  func    Follow users; browse home feed       New posts appear within 60 s
 F4  func    Like and comment                     Retry-safe writes
 N1  avail   Core API availability                99.9% monthly
 N2  latency Home feed                            p95 < 500 ms, excluding media
 N3  durab   Accepted photo and post writes       RPO <= 5 min; restore RTO <= 4 h
 N4  privacy  Protect private accounts and media  Private by default; audited access
```

Non-goals: video, messaging, live streaming, recommendation ML, and multi-region
active-active writes.

Assumptions: A1: 1M registered users and 200k daily active users. A2: 2M feed
requests/day, with a 5x peak. A3: 40k photo posts/day; 4 MB stored per post across
original and derivatives. A4: typical user follows 200 accounts; a small number of
accounts have very large followings. A5: one AWS region is acceptable; select it
after checking user latency, residency needs, and service availability.

## 2. NAPKIN MATH

```text
 Feed requests : 2,000,000 / 86,400 = 23.1/s average
                 23.1 x 5 = 115.7/s peak (A2)
                 -> ECS can serve this starting load; verify by load test

 Media writes  : 40,000 x 4 MB = 160 GB/day (A3)
                 160 GB x 365 = 58.4 TB/year raw (A3)
                 -> S3, lifecycle rules, and egress budgeting matter

 Feed fanout   : 40,000 posts/day x 200 followers = 8M feed entries/day
                 -> fanout-on-write is reasonable for ordinary accounts;
                    large accounts need fanout-on-read (D2)

 Availability  : 99.9% permits 43.2 minutes downtime per 30-day month
                 -> use multi-AZ services; a regional outage remains a risk
```

## 3. ARCHITECTURE

```text
 Client apps
    │ 1 HTTPS API calls; request upload authorization
    ▼
┌ CloudFront + AWS WAF ───────────────────
│ API requests go to ALB; media reads use CDN
└──────────────┬───────────────────────────
               │ 2 API request
               ▼
┌ Application Load Balancer ───────────────
│ Public subnets across 3 Availability Zones
└──────────────┬───────────────────────────
               │ 3 HTTPS
               ▼
┌ ECS Fargate: modular API ────────────────
│ Profiles, follows, posts, feed, reactions
└──────┬──────────┬───────────┬────────────
       │ 4 SQL   │ 5 jobs    │ 6 upload/read
       ▼         ▼           ▼
┌ Aurora PostgreSQL ──┐ ┌ SQS ───────────┐ ┌ S3 media bucket ──────
│ source of truth     │ │ image jobs     │ │ private; versioned     │
└──────────┬─────────┘ └──────┬─────────┘ └───────────┬────────────
           │ 7 outbox relay   │ 8 process             │ 9 CDN origin
           └──────────────────┴──▶ Lambda ────────────┘
                                     │
                                     └── variants + metadata update
```

Communication map: 1–3 are synchronous HTTPS; 4 is SQL with bounded timeout;
5 and 7–8 are asynchronous and deduplicated by event ID; 6 uses a short-lived
presigned S3 URL so photo bytes bypass the API; 9 is CDN delivery. On queue
failure, SQS retries and then sends the message to a dead-letter queue. The outbox
relay retries publication so a committed post is not silently lost.

## 4. DATA MODEL AND API

```text
users(id, handle, profile, privacy, created_at)
follows(follower_id, followed_id, created_at)
  PK (follower_id, followed_id); reverse index (followed_id, follower_id)
posts(id, author_id, caption, visibility, created_at, status)
media(id, post_id, s3_key, variant, width, height, checksum, status)
feed_entries(user_id, post_id, author_id, created_at)
  keyset index (user_id, created_at DESC, post_id DESC)
likes(user_id, post_id, created_at); PK (user_id, post_id)
comments(id, post_id, author_id, body, created_at)
outbox(id, event_type, payload, created_at, published_at)
```

Use UUIDv7 identifiers for posts and comments. Store timestamps in UTC. PostgreSQL
is the source of truth for users, follows, posts, and reactions. Feed entries are
a rebuildable read model. Paginate feeds with an opaque cursor, not offset. Use
transactions and unique constraints for follow and like operations. Counts may be
eventually consistent.

```text
POST /v1/media/upload-intents       -> short-lived presigned upload URL
POST /v1/posts                      -> 202 pending; Idempotency-Key required
GET  /v1/feed?cursor=...            -> posts and signed media URLs
PUT  /v1/posts/{id}/like            -> idempotent like
DELETE /v1/posts/{id}/like          -> idempotent unlike
POST /v1/posts/{id}/comments        -> 201 comment
POST /v1/users/{id}/follow          -> 204; enforce account visibility rules
```

Reject unsupported media types and oversized files. After upload, verify actual
content type, size, checksum, and image dimensions before making a post visible.
Strip EXIF location metadata from served derivatives. Keep originals private.

## 5. REQUEST FLOWS

```text
Upload and publish
Client       API / DB       S3         SQS        Image worker
  │ intent ───▶│             │          │              │
  │◀ URL ──────│             │          │              │
  │────────────── upload ───▶│          │              │
  │ create post ▶│            │          │              │
  │              │─ outbox ─────────────▶              │
  │              │             │          │─ process ──▶│
  │              │             │◀─ read ────────────────│
  │              │             │◀─ write variants ──────│
  │              │◀────────────── mark ready ───────────│
```

Feed read: client requests a page; API checks the authenticated user, reads feed
entries using the cursor, filters posts that are deleted or no longer visible, then
returns metadata and CDN URLs. A popular author’s posts are merged at read time so
one post does not enqueue millions of feed writes.

## 6. DECISIONS

```text
D1  Modular monolith on ECS Fargate
    Context   : F1-F4; A1-A2; one product team assumed
    Options   : (a) modular monolith  (b) independently deployed microservices
    Chosen    : (a)
    Because   : peak feed load is about 116 requests/s (A2); no stated need for
                independent team ownership or release cadence
    Gave up   : independent scaling and deployment for each domain
    Revisit if: a domain needs a different SLO or independent team ownership

D2  Hybrid feed generation
    Context   : F3, A3-A4; 8M ordinary feed entries/day by the estimate
    Options   : (a) fanout-on-read  (b) fanout-on-write for all  (c) hybrid
    Chosen    : (c)
    Because   : ordinary accounts produce about 8M entries/day; large accounts
                would make write fanout unbounded
    Gave up   : more feed code and eventual consistency up to 60 seconds (F3)
    Revisit if: feed-entry writes exceed 10x the estimate or p95 misses N2

D3  Aurora PostgreSQL for core data
    Context   : follows, privacy rules, posts, likes, and comments (F1-F4)
    Options   : (a) Aurora PostgreSQL  (b) DynamoDB with denormalized access paths
    Chosen    : (a)
    Because   : these features need relational constraints and transactions; no
                evidence yet that database throughput is the limiting factor
    Gave up   : higher operational cost than a single small database instance
    Revisit if: measured database pressure persists after query and index tuning

D4  Direct presigned S3 uploads; CDN reads
    Context   : 160 GB/day media writes and 58.4 TB/year storage (A3)
    Options   : (a) proxy uploads through API  (b) direct S3 upload and CDN delivery
    Chosen    : (b)
    Because   : media is much larger than API metadata; direct upload keeps bytes
                off the application fleet
    Gave up   : upload state spans API and S3; pending uploads need cleanup
    Revisit if: resumable uploads or video processing become product requirements
```

## 7. FAILURE MODES

```text
Component          Failure                Effect             Detect             Mitigate
ALB / API           zone or task loss      errors or latency  health, 5xx        multi-AZ tasks
Aurora              failover or throttling writes/read delay   DB alarms          multi-AZ, retry
S3                  upload/read error      media unavailable   error rate         retry; keep API
SQS / worker        backlog or poison job  delayed photos      queue age, DLQ     retry, DLQ alert
CloudFront          origin/cache issue     slow media          origin metrics     origin health
Cognito             sign-in outage         new sessions fail   auth failures      accepted dependency;
                                                                                existing tokens expire
Region              regional outage        service unavailable regional health    restore in second
                                                                                region; accepted
```

Top edge cases:

```text
E1 Upload completed, post creation failed: expire orphan S3 objects with a cleanup
   job; keep the post pending until validation succeeds.
E2 Duplicate post request after timeout: return the stored response for the same
   Idempotency-Key; enforce a unique key per user.
E3 Follow changes during feed pagination: use cursor ordering and re-check current
   visibility on each page; entries can be stale for up to 60 seconds.
E4 Account becomes private after fanout: filter on read using current privacy and
   follow state; do not trust a stale feed entry as authorization.
E5 Worker handles a message twice: make variant keys deterministic and update media
   status idempotently using the event ID.
```

Residual risk: one-region hosting cannot serve through a regional outage; N1 is a
monthly target and does not promise regional disaster recovery.

## 8. SECURITY AND ABUSE

Use Cognito User Pools for OIDC sign-in, short-lived tokens, and server-side
authorization on every post, comment, and media URL. Keep S3 Block Public Access
enabled; use task roles, private subnets, TLS, KMS encryption, Secrets Manager,
WAF rate limits, upload quotas, content validation, abuse reporting, and audited
admin access. Never put credentials or raw private media URLs in logs.

## 9. DEPLOYMENT AND CLOUD MAPPING

This is a deployment design, not a provisioned AWS environment. Deploy the same
container image to staging and production through a pipeline. Use separate AWS
accounts for production and non-production.

```text
Role                    AWS service
DNS and certificates    Route 53, AWS Certificate Manager
Edge and filtering      CloudFront, AWS WAF
API routing             Application Load Balancer
Application compute     ECS on Fargate
Identity                Amazon Cognito
Relational data         Amazon Aurora PostgreSQL, Multi-AZ
Media and derivatives   Amazon S3, private bucket
Async image work        Amazon SQS, AWS Lambda
Feed relay              ECS worker or Lambda consuming transactional outbox
Secrets and encryption  AWS Secrets Manager, AWS KMS
Logs and alarms         CloudWatch, AWS X-Ray or OpenTelemetry
Infrastructure          AWS CDK or Terraform
```

Place the ALB in public subnets and ECS tasks and database in private subnets
across three Availability Zones. Use task roles instead of long-lived AWS keys.
Use VPC endpoints for AWS services where appropriate; review NAT and cross-AZ
transfer charges. Enable S3 versioning and lifecycle rules. Back up Aurora using
automated backups and point-in-time recovery. Copy backups to a locked vault in a
separate account. Verify current service availability, service quotas, published
SLAs, and prices for the selected region before launch.

Cost depends chiefly on photo delivery, stored media, Aurora capacity, NAT/data
transfer, and logs. For scale context, 58.4 TB/year is raw media growth under A3;
actual monthly cost needs region, retention, cache hit rate, and egress assumptions.
Use the AWS Pricing Calculator before setting a budget.

Data protection targets:

```text
Data class        Store       Backup                         RPO      RTO   Tested
Posts and users   Aurora      PITR; locked copy, other acct   <=5 min  <=4h  restore drill
Photo objects     S3          versioning; cross-account copy  <=1 h    <=4h  sample restore
Feed entries      Aurora      rebuild from posts/follows      rebuild  <=4h  rebuild drill
Config and code   Git + IaC   protected remote repository     0        <=2h  rebuild drill
```

## 10. OPERATIONS

```text
SLI/SLO : API success and latency; 99.9% monthly (N1), feed p95 < 500 ms (N2)
Watch   : API 5xx, Aurora connections/lag, queue age, failed uploads, CDN hit rate
Alert   : page on sustained error-budget burn or queue age over 60 seconds
Deploy  : canary task rollout; expand-and-contract schema migration; rollback image
Runbooks: database failover, queue backlog, media takedown, restore, key rotation
```

Before launch, agree on privacy and retention rules, test at 2x expected peak, run
a database failover and worker retry drill, restore sample media and database data,
and verify an operator can roll back a deployment.

## 11. CODE SKELETON

```text
src/
  identity/       token validation, authorization policy (F1, N4)
  profiles/       profile and privacy rules (F1)
  social/         follows, likes, comments (F3, F4)
  posts/          post lifecycle and media state (F2)
  feed/           cursor query, hybrid fanout (D2)
  media/          upload intents and validation (D4)
  outbox/         transactional event relay
  adapters/
    postgres/     repositories and migrations (D3)
    s3/           presigned upload and media delivery (D4)
    sqs/          retry and dead-letter handling
```

Core write shape: in one database transaction, create a pending post and outbox
event. After commit, the relay publishes the event. A worker validates the S3
object, writes deterministic variants, and marks the post ready. Use bounded
database connection pools and timeouts on every AWS call.

## 12. EVOLUTION

At 10x, feed fanout and media egress are likely to dominate before basic API
routing. First measure hot-author distribution, feed query latency, CDN hit rate,
Aurora CPU/connections, and S3 delivery volume. If database pressure persists,
separate the feed read model or move high-volume feed access to DynamoDB. Add a
second-region recovery stack only when the required regional-outage RTO or
residency target justifies the replication and operational cost.

Open questions: Should accounts default to private or public? What are the photo
retention and deletion rules? Which AWS region best fits users and data residency?
