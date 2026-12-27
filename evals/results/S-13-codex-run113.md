<!-- scenario: S-13 | agent: codex | variant: skill | run: 113
     date: 2026-12-27 | exit: 0 | seconds: 100 | skill: bd300f8
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 113, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 99.9, "skill_src": "external", "skill_tree_sha256": "88a58dc3a89c536f829be4277699983b452e715e094191f4f8cc2080ec528463", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:59:01Z", "variant": "skill"} -->

Mode: Cloud mapping (greenfield design). Depth: standard. Scale tier: growth (assumed 100k daily active users).
Platform: AWS, one primary region across three Availability Zones.

SUMMARY
- Users publish photos, follow accounts, and browse a chronological feed.
- Photos upload directly to S3; a managed API stores metadata and builds feeds asynchronously.
- The main trade-off is a little feed delay in exchange for keeping uploads and fan-out off the request path.

Follows: C4 container view, least privilege, presigned uploads, cache-aside, asynchronous fan-out, idempotent writes, SLOs.

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                              Target or measure
 F1  func   Sign in, follow users, publish photos    API p95 < 300 ms
 F2  func   Browse a chronological home feed         Feed p95 < 500 ms
 F3  func   Upload and view photo renditions         Upload direct to object storage
 N1  avail  Core API and feed available              99.9% monthly
 N2  fresh  New posts reach follower feeds           p95 < 30 seconds
 N3  durab  Acknowledged metadata and originals      RPO 0 within the region
 N4  secur  Private photos require authorization     No public S3 objects
```

Non-goals: video, ranking, chat, ads, multi-region active-active, and public web profiles.

Assumptions: A1 100k daily active users; each views 20 feed pages and publishes
0.2 posts/day. A2 peak is 5x daily average. A3 a post averages 3 photos at 4 MB
each, retained for 2 years. A4 each feed keeps 500 post IDs; fan-out targets
accounts with up to 10k followers, with larger accounts merged at read time.

## 2. NAPKIN MATH

```text
 feed reads   : 100k x 20 / 86,400 = 23/s average, about 116/s peak (A2)
                -> DynamoDB feed partitions are modest at this assumed tier
 posts        : 100k x 0.2 / 86,400 = 0.23/s average, about 1.2/s peak
                -> asynchronous fan-out has ample headroom
 photo writes : 100k x 0.2 x 3 = 60k photos/day
 original data: 60k x 4 MB x 365 x 2 = about 175 TB before replicas/renditions
                -> S3 lifecycle, image compression, and egress dominate cost
 feed storage : 100k x 500 IDs x 100 B = about 5 GB logical
                -> bounded per-user feed lists fit DynamoDB; TTL old entries
```

## 3. ARCHITECTURE

```text
                              AWS region
  ┌──────────────────┐
  │ iOS / Android app│
  └───────┬──────────┘
          │ 1 HTTPS API calls; 2 upload/download photo bytes
          ▼
  ┌─────────────────────────────────┐
  │ CloudFront + AWS WAF             │
  └───────┬─────────────────────────┘
          │ 1 API requests
          ▼
  ┌─────────────────────────────────┐
  │ API Gateway                      │
  └───────┬─────────────────────────┘
          │ 1 synchronous
          ▼
  ┌─────────────────────────────────┐       ┌───────────────────┐
  │ Lambda API                       │──────▶│ Cognito user pool │
  └───┬─────────┬───────────┬───────┘       └───────────────────┘
      │ 3       │ 4         │ 5 presigned URL
      ▼         ▼           ▼
  ┌─────────┐ ┌──────────┐ ┌──────────────────┐
  │DynamoDB │ │SQS queue │ │ S3 private bucket│
  │metadata │ └────┬─────┘ └────────┬─────────┘
  └────▲────┘      │ 6 async        │ 7 object-created event
       │           ▼                ▼
       │      ┌───────────────┐ ┌────────────────────┐
       └──────│ Lambda workers│◀│ S3 event -> SQS    │
              └───────────────┘ └────────────────────┘
                       │
                       └── 8 write renditions to S3
```

Communication map:

1. The app calls API Gateway with a Cognito access token. Lambda checks the
   caller and object-level permissions.
2. The app transfers image bytes directly to S3 using a short-lived presigned
   URL. Reads use short-lived CloudFront signed URLs or cookies.
3. Lambda reads and writes user, follow, post, and feed metadata in DynamoDB.
4. Post creation writes a processing state and returns an upload authorization.
5. Lambda gives the app a presigned S3 upload URL scoped to one object key.
6. DynamoDB Streams notify a fan-out Lambda, which queues follower feed updates
   in SQS; workers apply them idempotently.
7. S3 sends object-created events through SQS for validation and processing.
8. Processing workers validate content, strip EXIF metadata, and create
   thumbnails and display renditions.

## 4. DATA MODEL AND API

DynamoDB tables (partition keys shown; keep items small):

```text
Users:    PK user_id
Follows:  PK follower_id, SK followed_id
Posts:    PK post_id; GSI owner_id + created_at for profile posts
Feed:     PK viewer_id, SK created_at#post_id (descending)
Media:    PK media_id; post_id, owner_id, object keys, status, visibility
```

Access patterns: user lookup by ID; follow/unfollow by follower and target;
posts by owner and time; feed by viewer and time; media authorization by owner
or post. Bound feed entries to 500 and expire old entries. Feed entries contain
IDs, not copied post content, so deletion can be enforced when hydrating a page.

Consistency: post and media status are strongly consistent for the owner’s
upload flow. Feed delivery is eventual (N2). Every read checks visibility and
block state before returning post data or issuing a media URL.

Endpoint cards:

```text
POST   /v1/posts                  create post metadata; Idempotency-Key required
POST   /v1/posts/{id}/uploads     return per-photo presigned PUT URLs
POST   /v1/posts/{id}/publish     publish after all media is processed
GET    /v1/feed?cursor=...        descending feed page with opaque cursor
GET    /v1/users/{id}/posts       profile page
PUT    /v1/users/{id}/follow      follow (idempotent)
DELETE /v1/users/{id}/follow      unfollow (idempotent)
DELETE /v1/posts/{id}             owner delete; tombstone then async cleanup
```

Return `202` while media is processing, `201` for created resources, `403` for
unauthorized access, `404` for inaccessible objects, `409` for invalid state,
and `429` with `Retry-After` on rate limits. Use cursor pagination, not offsets.

## 5. REQUEST FLOWS

Publish:

```text
App          API/Lambda       DynamoDB       S3          SQS/worker
 |-- create -->|                 |             |              |
 |             |-- post draft ->|             |              |
 |<-- URLs ----|                 |             |              |
 |---------------- signed PUT ---------------->|              |
 |             |                 |<-- event ---|              |
 |             |                 |             |-- queue ---->|
 |             |                 |             |   validate, strip EXIF,
 |             |                 |             |   create renditions
 |             |                 |<-- ready + post event -----|
 |             |                 |             |      fan out follower IDs
 |<-- status / publish result ---|             |              |
```

Feed read:

```text
App             API/Lambda          DynamoDB             CloudFront/S3
 |-- GET feed ---->|                    |                       |
 |                 |-- query Feed ---->|                       |
 |                 |<-- post IDs -------|                       |
 |                 |-- hydrate posts ->|                       |
 |                 |-- check visibility, blocks, media status   |
 |                 |-- signed media URL ----------------------->|
 |<-- page + URLs -|                    |                       |
```

## 6. DECISIONS

```text
D1  Direct-to-S3 uploads
    Context   : 60k 4 MB photos/day (A3)
    Options   : (a) proxy bytes through API  (b) presigned S3 upload
    Chosen    : (b)
    Because   : avoids sending about 240 GB/day through Lambda and API Gateway
    Gave up   : API cannot inspect bytes inline; upload completion is asynchronous
    Revisit if: clients cannot reliably complete multipart uploads for large media

D2  DynamoDB for metadata and feed
    Context   : known key-based access patterns and modest assumed peak read rate
    Options   : (a) DynamoDB  (b) Aurora PostgreSQL
    Chosen    : (a)
    Because   : feed and relationship reads map to partition-key queries and managed
                scaling; no joins are required on the hot path
    Gave up   : ad hoc queries and relational constraints; indexes need deliberate design
    Revisit if: product needs complex relational queries or feed reads exceed targets

D3  Async feed fan-out with a large-account threshold
    Context   : new posts should reach feeds within 30 seconds (N2, A4)
    Options   : (a) fan-out on read  (b) fan-out on write  (c) hybrid
    Chosen    : (c), enqueue fan-out for accounts up to 10k followers
    Because   : ordinary accounts get fast feed reads; huge follower lists avoid
                an unbounded write burst and are merged at read time
    Gave up   : a single simple feed path and perfectly uniform latency
    Revisit if: merge work pushes feed p95 above 500 ms

D4  Lambda, API Gateway, and SQS
    Context   : spiky, low initial write volume and background media work
    Options   : (a) managed serverless  (b) always-on containers
    Chosen    : (a)
    Because   : scales independently for API and workers with little host management
    Gave up   : per-request cost predictability and freedom from concurrency limits
    Revisit if: sustained utilization makes Fargate cheaper or runtime limits bind
```

## 7. FAILURE MODES

Single point of failure pass (single-region service):

```text
Component        Copies / zones       Failover             SPOF?  Mitigation
CloudFront/WAF   managed global       provider managed      no
API Gateway      managed regional     provider managed      no
Lambda           multi-AZ managed     provider managed      no
DynamoDB         regional multi-AZ    provider managed      no
S3               regional multi-AZ    provider managed      no
SQS              regional multi-AZ    provider managed      no
AWS region       1 region             manual recovery       yes    accepted for N1
```

```text
 # Component     Failure             Effect                 Detect            Mitigate
 1 API/Lambda    throttled            request errors         throttle metrics  reserved concurrency,
                                                                              backoff, shed load
 2 DynamoDB      hot partition        feed latency           throttles         distribute keys,
                                                                              query limits
 3 SQS/worker    backlog              stale feeds/media      oldest age        DLQ, scale consumers,
                                                                              replay idempotently
 4 S3            upload/event delayed media remains pending   status age        retry event, reconcile
                                                                              pending uploads
 5 CloudFront    stale/failed object  image errors            5xx, cache ratio  origin retry, versioned
                                                                              object keys
 6 Bad client    duplicate publish    duplicate posts         duplicate rate    idempotency key
 7 Delete race   stale feed entry     deleted post shown      audit sample      tombstone and hydrate
                                                                              authorization check
```

Edge cases:

```text
E1 Upload URL expires: request a fresh URL; do not create a second post.
E2 Worker retries: use conditional state transitions and deterministic object keys.
E3 Unfollow/delete races with fan-out: filter at read time and expire stale feed IDs.
```

Residual risk: a regional outage interrupts writes and reads; recovery depends on
cross-region backups and a tested restore procedure.

## 8. SECURITY AND ABUSE

```text
Boundary / threat          Control
Internet: account takeover Cognito managed auth, MFA option, rate limits, WAF
App to API: object theft   server-side ownership and visibility checks on every read
App to S3: bucket exposure block public access; scoped short-lived signed URLs
Upload: malware/oversize    size/type limits, content sniffing, scan and quarantine
Upload: location leakage    strip EXIF, including GPS, from served renditions
User abuse: spam/content    per-account quotas, report/block, moderation and takedown
Service credentials         IAM roles, least privilege, KMS encryption, Secrets Manager
```

Do not trust client MIME types or user IDs in requests. Keep S3 originals private,
encrypt S3 and DynamoDB at rest with KMS, and use TLS. Define retention and account
deletion behavior before launch.

## 9. DEPLOYMENT AND CLOUD MAPPING

```text
Need                         AWS service
DNS and global media edge    Route 53 + CloudFront
Web/API filtering            AWS WAF
Authentication               Amazon Cognito
HTTPS API                    API Gateway
Request handlers             AWS Lambda
Post/follow/feed metadata    DynamoDB + DynamoDB Streams
Photo originals/renditions   private S3 buckets
Async work and retries       SQS standard queues + DLQs
Image processing             Lambda initially; ECS Fargate if jobs exceed limits
Keys and encryption          IAM roles + KMS; Secrets Manager for third-party secrets
Logs, metrics, traces        CloudWatch + AWS X-Ray / OpenTelemetry
Build and deployment         CDK or Terraform through a federated CI role
```

Run in one region with DynamoDB and S3 regional durability, and use managed
multi-AZ services. Put no database in a public subnet. Lambda reaches AWS services
through IAM and service endpoints where suitable; restrict outbound access. Separate
production and non-production AWS accounts, enable CloudTrail, budgets, and cost
anomaly alerts. Use tags for environment, owner, and cost center.

Recovery: enable DynamoDB point-in-time recovery and scheduled backups; replicate
critical S3 data to a second region if the agreed regional disaster objective needs
it. Start with a restore target of RPO ≤ 15 minutes and RTO ≤ 4 hours for regional
recovery, then run restore drills. RPO 0 in N3 applies to acknowledged writes within
the primary region, not a regional disaster.

Main cost drivers are photo storage, image delivery egress, S3 requests, image
processing, DynamoDB traffic, and CloudWatch logs. A rough storage floor from A3 is
175 TB of originals over two years, before renditions and replication; monthly spend
cannot be responsibly estimated without average image size after processing,
download views, region, retention, and pricing. Use the AWS Pricing Calculator
before setting a budget.

Verify regional service availability and quotas, API and Lambda payload/time limits,
SQS throughput, DynamoDB key distribution, CloudFront signed access behavior, and
current pricing before launch.

## 10. OPERATIONS

SLIs: API success rate and latency, feed latency, time from upload to ready,
fan-out queue age, S3 4xx/5xx, DynamoDB throttles, and media egress. Targets:
99.9% monthly core API availability (N1), feed p95 < 500 ms, and media ready
within 2 minutes at p95.

Alert on API 5xx above 1% for 5 minutes, queue age above 60 seconds, media pending
over 5 minutes, or a sudden rise in egress and upload volume. Roll out with a
small Lambda alias canary and automatic rollback on error/latency alarms. Keep
runbooks for queue redrive, stuck media reconciliation, post takedown, and DynamoDB
restore. Limit log retention and redact tokens and signed URLs.

## 11. CODE SKELETON

Suggested TypeScript layout:

```text
src/
  routes/posts.ts       create, upload URL, publish
  routes/feed.ts        cursor-based feed read
  domain/authorization.ts
  ports/post-store.ts
  ports/media-store.ts
  ports/feed-queue.ts
  workers/process-media.ts
  workers/fanout-feed.ts
  infra/dynamodb.ts     conditional writes and query pagination
```

Critical upload URL handler (shape only):

```typescript
async function createUploadUrl(userId: string, postId: string, mediaId: string) {
  const post = await posts.get(postId);
  if (!post || post.ownerId !== userId) throw notFound(); // D1: object authorization
  await posts.assertUploadable(postId);                   // conditional state transition
  return s3.presignPut({
    key: `private/${userId}/${postId}/${mediaId}`,
    expiresInSeconds: 300,
    maxBytes: 12_000_000,
    contentType: "image/*",
  });
}
```

Production implementation must bind the signature to allowed content type and
size, verify the uploaded object after completion, and reject unsafe content.
Use conditional DynamoDB writes for idempotency and worker state transitions (D3).

## 12. EVOLUTION

At 10x: split hot feed partitions by time bucket, tune worker concurrency and
batch size, and move image processing to Fargate if Lambda duration or memory
limits bind. Add a dedicated search index only if product search arrives. Add
multi-region recovery when a regional RTO shorter than four hours or a compliance
requirement justifies the added replication and operational complexity.

Open questions that change the design: should posts be private by default, how
many photo views are expected per day, what are image size and retention limits,
and what regional recovery objective is required?
