<!-- scenario: S-13 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 203
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->

Greenfield design + AWS cloud mapping — standard depth, growth-stage app.

Use a modular backend on ECS Fargate, PostgreSQL for app data, and S3 for photos.
Upload directly to S3; process photos asynchronously; deliver images through CloudFront.
This is a deployment design, not a live deployment: this session has read-only access.

**1. Requirements and assumptions**

- **F1:** Accounts, profiles, photo uploads, captions, and deletion.
- **F2:** Follow users, browse a chronological feed, like photos, and comment.
- **F3:** Public and followers-only photos; report abusive content.
- **N1:** Target 99.9% monthly API availability; p95 API latency below 300 ms, excluding uploads.
- **N2:** Target 95% of valid photos ready within 30 seconds of upload.
- **N3:** Private media requires authorization; previously issued access expires within 60 seconds.
- **A1:** 100,000 daily active users, 20 API requests and 50 image views per user daily; 5× peak traffic.
- **A2:** 10,000 uploads/day; average original 5 MB, derivatives total 1 MB; average served image 200 KB.
- **A3:** Small engineering team; TypeScript; one AWS region initially. Video, ranked recommendations, and regional failover are out of scope.

**2. Napkin math**

```text
Workload                  Calculation                         Design consequence
API traffic               100k × 20 / 86,400 ≈ 23 req/s        Modest API workload
Peak API traffic          23 × 5 ≈ 116 req/s                  Load-test before sizing
Image delivery            100k × 50 × 200 KB ≈ 1 TB/day       CDN; about 30 TB/month
Media growth              10k × 6 MB = 60 GB/day              About 22 TB/year
Peak uploads              10k / 86,400 × 5 ≈ 0.58/s           Queue absorbs bursts
Photo metadata*           10k × 2 KB × 365 ≈ 7.3 GB/year      Relational store fits
```

*Metadata estimate excludes indexes, comments, likes, follows, and backups. Media storage is logical storage before deletion or lifecycle policies; do not multiply it by S3’s internal redundancy. PostgreSQL standby and backups add separate storage costs.

The likely first pressure points are media delivery cost and feed queries, rather than API compute.

**3. Architecture**

The core entities are users, photos, follow relationships, likes, and comments. Access patterns are photo lookup, posts by author, and recent posts from followed authors. These relationships favor a relational database.

```text
┌────────────────────┐
│ Mobile / web client│
└────────────────────┘
  │
  ├──(1) sign-in [sync]──────────────> Cognito
  │
  ├──(2) JSON + token [sync]─────────> ALB + WAF
  │                                      │
  │                                 (3) route [sync]
  │                                      ▼
  │                                 ECS Fargate API
  │                                      │
  │                                 (4) SQL [sync]
  │                                      ▼
  │                                 RDS PostgreSQL
  │
  ├──(5) signed upload [sync]────────> S3 quarantine
  │                                      │
  │                                 (6) event [async]
  │                                      ▼
  │                                     SQS ── failed jobs [async] ──> DLQ
  │                                      │
  │                                 (7) consume [async]
  │                                      ▼
  │                                 Fargate worker
  │                                      ├──(8) variants [sync]──> S3 media
  │                                      └──(9) READY [sync]─────> PostgreSQL
  │
  └──(10) signed image GET [sync]────> CloudFront
                                         │
                                    (11) cache miss [sync]
                                         ▼
                                      S3 media
```

API and worker share one codebase but run as separate services, so image processing cannot exhaust API resources.

**4. Data model and API**

```text
Entity       Keys / important fields                 Main indexes
users        id PK, auth_subject UNIQUE, handle      UNIQUE(handle)
follows      follower_id, followed_id, status         PK(follower_id, followed_id)
photos       id PK, owner_id, state, visibility,      (owner_id, created_at DESC, id)
             source_key, source_version, created_at
variants     photo_id, kind, object_key               PK(photo_id, kind)
likes        user_id, photo_id                        PK(user_id, photo_id)
comments     id PK, photo_id, author_id, body          (photo_id, created_at, id)
upload_keys  user_id, idempotency_key, request_hash,   UNIQUE(user_id, idempotency_key)
             photo_id
```

Photo states: `PENDING → PROCESSING → READY`, with `REJECTED` and `DELETED` terminal states.

```text
POST   /uploads                 Create photo record and signed upload authorization
GET    /photos/:id              Metadata, state, authorized media URLs
GET    /feed?cursor=...         Recent READY photos from followed authors
PUT    /photos/:id/like         Idempotent like
DELETE /photos/:id/like         Idempotent unlike
POST   /photos/:id/comments     Create comment
PUT    /users/:id/follow        Follow or request approval
DELETE /photos/:id              Hide immediately; enqueue physical cleanup
```

Use database transactions for permissions and mutations. Unique constraints prevent duplicate likes and follows. Feed pagination uses `(created_at, id)` cursors; processing and aggregate counts may be eventually consistent.

Return `409` for an idempotency key reused with different input, `429` for throttling, and retryable `503` for temporary dependency failures.

**5. Request flows**

```text
Upload:
Client → API → database: authorize; commit PENDING photo + idempotency record
API → Client: short-lived upload authorization for a server-generated object key
Client → S3: upload bytes
S3 → SQS → Worker: process event
Worker → S3: read exact source version; validate; strip EXIF; generate variants
Worker → database: transactionally record variants and mark READY
Client → API: poll state; photo becomes visible when READY

Read:
Client → API → database: authenticate; query feed; enforce visibility
API → Client: metadata + short-lived CloudFront URLs
Client → CloudFront → S3 on cache miss: retrieve image
```

Bind processing to an exact uploaded object version. Upload authorization can be reused before expiry, so an overwrite must not silently replace an approved image.

Workers tolerate duplicate and out-of-order notifications; AWS explicitly documents these delivery properties. Use deterministic variant keys and conditional database transitions. A reconciliation job checks uploads stuck in processing. [S3 event delivery documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)

**6. Decisions**

```text
D1  Modular backend on managed containers
    Context   : small team, moderate traffic (A1, A3)
    Options   : (a) ECS Fargate modular app  (b) separately deployed microservices
    Chosen    : (a)
    Because   : roughly 116 peak API req/s does not justify distributed business logic
    Gave up   : independent deployment of every feature
    Revisit if: multiple teams repeatedly block each other's releases

D2  PostgreSQL with feed assembled on read
    Context   : relationship queries and transactional permissions (F2, F3)
    Options   : (a) relational joins  (b) DynamoDB with precomputed feed entries
    Chosen    : (a)
    Because   : A1 permits testing a simpler indexed query before maintaining fan-out
    Gave up   : predictable read cost for users following very many accounts
    Revisit if: feed p95 exceeds 200 ms after query and index tuning

D3  Direct uploads and queued processing
    Context   : 60 GB/day ingestion; untrusted image decoding (A2, F1)
    Options   : (a) process within API requests  (b) object store + queue + worker
    Chosen    : (b)
    Because   : isolates expensive processing and keeps uploads off API servers
    Gave up   : immediate publication; requires retries and reconciliation
    Revisit if: queue age exceeds 15 seconds persistently; increase worker capacity

D4  Private origin with signed media access
    Context   : followers-only content and 1 TB/day delivery (F3, N3)
    Options   : (a) API proxies every image  (b) CDN with short-lived signed URLs
    Chosen    : (b)
    Because   : avoids sending media bandwidth through application containers
    Gave up   : revocation is bounded by URL expiry; downloaded copies remain accessible
    Revisit if: immediate revocation is mandatory; add per-request edge authorization
```

S3 supports direct uploads using presigned authorization. CloudFront supports signed access and origin access control to prevent direct reads from the media bucket. [S3 uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html), [CloudFront access controls](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/data-protection-summary.html)

**7. Failure modes**

```text
Component     Failure / effect          Detection            Mitigation; residual risk
API / ALB     Task or zone loss         Health checks, 5xx   Multi-AZ tasks; brief disruption
PostgreSQL    Down or slow queries     Errors, query p95    Multi-AZ, timeouts; failover pause
Worker        Crash or invalid image   Queue age, DLQ       Retry, isolate decoding; delay
Queue/events  Duplicate or stale event State conflicts      Version checks; reconcile omissions
S3            Upload/write failure     Error rates          Bounded retries; photo stays pending
CloudFront    Access/cache error       Synthetic private GET Fail closed; media unavailable
Cognito       Sign-in unavailable      Login failures       Cached JWT keys; new logins blocked
Permissions   Incorrect visibility     Access-control tests Central authorization; audit exposure
Deletion      Partial cleanup          Tombstone backlog    Retry purge; bytes may persist briefly
```

RDS Multi-AZ provides a standby for failover; the standby in a Multi-AZ **DB instance** deployment does not serve reads. [RDS documentation](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html)

**8. Security and abuse**

Enforce ownership and visibility on every API operation; derive the user identity from verified tokens. Keep both buckets private, and allow CloudFront to read only approved media.

Limit upload size, decoded pixel count, and processing time. Validate actual file signatures, strip location metadata, and decode in isolated workers. Add per-user upload quotas, API rate limits, reporting, and a moderation queue.

Use TLS, encryption at rest, task IAM roles, and Secrets Manager. Never log signed URLs or tokens. Deletion must cover originals, variants, object versions, CDN invalidation, and documented backup retention. Existing downloaded copies cannot be recalled.

**9. Deployment and AWS mapping**

```text
Backend component          AWS service / configuration
Authentication             Cognito user pool
DNS and TLS                Route 53 + ACM
API ingress                Application Load Balancer + AWS WAF
API runtime                ECS Fargate service, at least two tasks across two AZs
Image workers              Separate ECS Fargate service; scale by queue age
Metadata and relationships RDS PostgreSQL Multi-AZ
Originals and variants     Separate private S3 buckets; lifecycle policies
Job queue                  SQS Standard + dead-letter queue
Image distribution         CloudFront + origin access control + signed URLs
Container registry         ECR
Secrets and permissions    Secrets Manager + IAM task roles
Monitoring and auditing    CloudWatch + OpenTelemetry + CloudTrail
Reconciliation scheduling  EventBridge Scheduler invoking an ECS task
Infrastructure delivery    AWS CDK / CloudFormation + CI using short-lived credentials
```

Fargate services support ALB integration and service autoscaling. [ECS documentation](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_services.html)

Assume `us-east-1` pending audience and residency requirements. Put ALB nodes in public subnets, containers in private subnets, and PostgreSQL in isolated database subnets. Allow database access only from application security groups. Use an S3 gateway endpoint; explicitly budget other endpoints and NAT access.

Separate production and staging accounts. Deploy infrastructure, migrations, containers, synthetic checks, then DNS. Keep sufficient existing capacity to survive a zone failure without waiting for autoscaling.

A preliminary **planning allowance is $3,000–$8,000/month**, not an AWS quote: approximately 30 TB/month delivery, 1.8–22 TB stored media depending on age, Multi-AZ database, API/worker compute, networking, and logs. Region, cache behavior, discounts, and retention can change this substantially. Validate with the [AWS Pricing Calculator](https://calculator.aws/).

Core service behavior checked against AWS public documentation on December 1, 2026. Before deployment, verify regional availability, Fargate quotas, database connection limits, pricing, and backup retention.

**10. Operations**

Measure API availability/latency, upload-to-ready time, queue age, database saturation, and media error rates. Page on sustained SLO burn, oldest job above 30 seconds, and any DLQ growth.

Use rolling deployments with health checks and automatic rollback. Make schema changes backward compatible. Test database restore and zone failure before launch; proposed database recovery targets are RPO ≤5 minutes and RTO ≤1 hour, subject to restore drills.

AWS operates managed infrastructure; the team remains responsible for application permissions, images, patches, data policies, and recovery validation.

**11. Code skeleton**

Illustrative TypeScript structure; adapters and full validation are omitted.

```text
src/
  auth/          token verification and authorization
  photos/        upload lifecycle and visibility
  social/        follows, likes, comments
  feed/          indexed chronological queries
  workers/       processing, reconciliation, deletion
  adapters/      PostgreSQL, S3, SQS, CloudFront
infra/           CDK stacks and environment configuration
```

```ts
interface PhotoStore {
  // D2: one transaction; unique(userId, key); reject changed request hash.
  reserveUpload(userId: string, key: string, hash: string): Promise<Photo>;
  findBySourceKey(key: string): Promise<Photo | null>;

  // D3: atomic conditional transition; never resurrect DELETED photos.
  publishIfPending(
    photoId: string, sourceVersion: string, variants: Variant[]
  ): Promise<void>;
}

async function processPhoto(event: ObjectCreated, deps: Dependencies) {
  const photo = await deps.db.findBySourceKey(event.key);
  if (!photo || photo.state !== "PENDING") return;

  // D3: exact version; bounded read/decode time and pixel count.
  const source = await deps.objects.readVersion(event.key, event.versionId);
  const variants = await deps.images.validateAndTransform(source);

  // D3: deterministic keys include source version; safe after partial retry.
  await deps.objects.writeVariants(photo.id, event.versionId, variants);
  await deps.db.publishIfPending(photo.id, event.versionId, variants);

  // Consumer acknowledges only after success; transient errors retry through SQS.
}
```

The consumer extends visibility during processing, sends persistent failures to the DLQ, and records invalid uploads as rejected. Cleanup removes orphaned variants after races with deletion.

**12. Evolution**

At 10× traffic, expect roughly 1,160 peak API requests/second and 10 TB/day of image delivery. Scale containers and workers first. If measured feed latency requires it, add cached or precomputed feeds; use hybrid fan-out for highly followed authors.

Add read replicas only for reads that tolerate lag. Add another region only when recovery or geographic latency requirements justify replication and operational complexity.

Containers, PostgreSQL exports, and object copies provide a migration path; identity and signed-access integration need provider-specific work. The main unresolved choices are audience location, retention, and whether 60-second private-access revocation is acceptable.
