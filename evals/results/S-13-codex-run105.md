<!-- scenario: S-13 | agent: codex | variant: skill | run: 105
     date: 2026-12-27 | exit: 0 | seconds: 97 | skill: 7307e12
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 105, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 96.9, "skill_src": "skills/archwright", "skill_tree_sha256": "d399308ec4f846c3b13bfda76c26048d4e21610f10c886fd454e229625b2d3a5", "skill_version": "7307e12", "timestamp_utc": "2026-12-27T12:03:03Z", "variant": "skill"} -->

Mode: Greenfield design. Depth: standard. Scale tier: growing consumer app.

**Summary**

- A modular monolith serves the API; uploads and photo delivery go directly through S3 and
  CloudFront.
- PostgreSQL owns users, relationships, posts, and permissions. SQS workers process photos and
  update feed projections asynchronously.
- Start in one AWS region across three Availability Zones. A regional outage remains a known risk.

Follows: C4 container view, ports and adapters, Twelve-Factor App, HTTP semantics (RFC 9110),
idempotent writes, asynchronous work queues, and AWS Well-Architected principles.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type   Requirement                                 Target or measure
F1  func   Upload, process, view, and delete photos     originals and variants in S3
F2  func   Follow accounts and browse a recent feed     cursor pagination
F3  func   Like and comment on posts                    likes unique per user/post
N1  avail  API and photo reads                           99.9% monthly availability
N2  perf   API requests                                  p95 < 300 ms, excluding upload
N3  durab  A confirmed photo upload                      RPO 1 h; restore target 4 h
N4  secur  User-owned content                            server-side access checks
```

Assumptions:

- A1: 50,000 daily active users, each uploading one photo per day.
- A2: Each user views 20 photos per day; peak traffic is 10 times the daily average.
- A3: Each original and its variants average 3 MB stored. Keep photos for three years.
- A4: One region, three Availability Zones; no strict residency or multi-region requirement.
- A5: A small team wants managed infrastructure and has no Kubernetes platform team.

Non-goals: video, live streaming, direct messages, and machine-learning feed ranking.

## 2. NAPKIN MATH

```text
 uploads/day : 50,000 users x 1 photo                 = 50,000 photos/day
 upload rate : 50,000 / 86,400                        = 0.58 photos/s avg
               0.58 x 10                              = 5.8 photos/s peak
 views/day   : 50,000 x 20                            = 1,000,000 views/day
 view rate   : 1,000,000 / 86,400                     = 11.6 views/s avg
               11.6 x 10                              = 116 views/s peak
 storage     : 50,000 x 3 MB x 365 x 3 years          = 164 TB logical
               -> before S3 versioning and backup copies
```

These rates fit a modest API fleet. Media storage and delivery dominate data volume, so originals
belong in object storage and should be served through a CDN.

## 3. ARCHITECTURE

```text
 Client app
   │ 1 API calls; 2 request upload URL; 5 read feed and photos
   ▼
 CloudFront + AWS WAF ─────── photo GETs ───────────────┐
   │ 3 API requests                                     │
   ▼                                                    ▼
 ALB, public subnets                              Private S3 origin
   │                                              originals + variants
   ▼
 ECS Fargate API, private subnets
   ├── 4 metadata and relationships ──▶ Aurora PostgreSQL, Multi-AZ
   ├── 6 upload / delete work ─────────▶ SQS ──▶ Lambda image workers
   └── 7 photo metadata ───────────────▶ S3, via short-lived signed URLs

 Secrets Manager + KMS      CloudWatch + OpenTelemetry
```

1. The app calls the API through CloudFront and WAF; the ALB routes requests to Fargate.
2. For an upload, the API checks ownership and returns a short-lived presigned S3 URL.
3. The app uploads directly to S3, avoiding API bandwidth and instance disk.
4. The API stores photo metadata and social data in Aurora.
5. CloudFront serves private photos using signed access and a private S3 origin.
6. SQS carries processing work; workers validate, strip location metadata, resize, and write variants.
7. The API marks a photo ready after processing succeeds. Retries are safe and duplicate-tolerant.

## 4. DATA MODEL AND API

```text
users(id, handle, created_at)                         unique handle
follows(follower_id, followed_id, created_at)         unique pair
posts(id, owner_id, caption, created_at, status)      index (owner_id, created_at)
photos(id, post_id, s3_key, checksum, status)         index (post_id)
likes(user_id, post_id, created_at)                   unique pair
comments(id, post_id, owner_id, body, created_at)     index (post_id, created_at)
```

Access patterns: user profile by handle; recent posts by owner; feed candidates from followed
accounts; likes and comments by post. Start with a time-bounded feed query over followed accounts.
If that query misses the latency target, add a derived feed projection.

```text
POST   /v1/uploads                 -> 201 {photo_id, upload_url}
POST   /v1/posts                   -> 201 {post_id}
GET    /v1/feed?cursor=...         -> 200 {items, next_cursor}
PUT    /v1/posts/{id}/like         -> 204; idempotent
DELETE /v1/posts/{id}/like         -> 204; idempotent
DELETE /v1/posts/{id}              -> 202; async object cleanup
```

Use opaque IDs, bounded page sizes, and keyset cursors. Return RFC 9457 problem details for errors.
Writes that may be retried accept an idempotency key.

## 5. REQUEST FLOWS

Upload:

```text
App          API             Aurora          S3             SQS       Worker
 │ request ──▶│                 │              │               │           │
 │            │ create pending ─▶              │               │           │
 │◀ signed URL│                 │              │               │           │
 │ upload directly ───────────────────────────▶│               │           │
 │            │◀ upload complete / callback ───│               │           │
 │            │ enqueue work ──────────────────────────────────▶│           │
 │            │                 │              │◀ read / write variants ──▶│
 │            │◀──────────── mark ready ───────│               │           │
```

Feed read: authenticate, fetch recent posts for followed accounts, filter blocked or deleted
content, and return a cursor page. Photo bytes load separately from CloudFront.

## 6. DECISIONS

```text
D1  API hosting
    Context   : A1, A2, N2, N1
    Options   : (a) ECS Fargate containers  (b) Lambda functions
    Chosen    : (a)
    Because   : peak API traffic is about 116 photo views/s; container concurrency is predictable
    Gave up   : paying for a small always-on baseline
    Revisit if: traffic becomes highly spiky and idle time dominates compute cost

D2  Metadata store
    Context   : F2 needs relational follows, posts, likes, and comments
    Options   : (a) Aurora PostgreSQL  (b) DynamoDB with access-pattern-specific tables
    Chosen    : (a)
    Because   : A1 and A2 describe relational queries at modest request rates
    Gave up   : DynamoDB's simpler horizontal scaling for known key lookups
    Revisit if: feed queries or write contention miss N2 after indexing and tuning

D3  Photo storage
    Context   : F1, N3, and A3 imply about 164 TB logical over three years
    Options   : (a) S3 object storage  (b) database large-object storage
    Chosen    : (a)
    Because   : 164 TB of media is better isolated from relational metadata and backups
    Gave up   : coordinating database state with asynchronous object processing
    Revisit if: compliance requires a different storage or key-management boundary

D4  Feed generation
    Context   : F2, A2
    Options   : (a) query followed accounts on read  (b) fan out posts into feed rows
    Chosen    : (a)
    Because   : 50,000 daily uploads is an initial workload where fan-out adds complexity
    Gave up   : feed reads may need several indexed queries
    Revisit if: feed p95 exceeds N2 or followed-account counts make queries too costly
```

## 7. FAILURE MODES

```text
Component          Copies / zones     Failure behavior                 SPOF or risk
API                3 / 3 AZs           ALB health checks replace tasks   no
Aurora             Multi-AZ             managed failover                  no; test failover
S3                 managed             retry and reconcile upload state  no
SQS / workers      managed / 3 AZs      retain work; DLQ after retries    no; delay possible
CloudFront         managed             origin fetch; retry on failure    no; verify config
AWS region         1 region             restore elsewhere from backups   yes; accepted by N1
Identity provider  1 provider           existing sessions may expire      yes; monitor outages
```

```text
Failure / edge case                 Handling
Worker crashes after writing files  Idempotent keys; retry; reconcile status
Upload succeeds, app loses response  Retry with same idempotency key; inspect upload state
Wrong file type or huge image       Validate bytes, dimensions, and size before processing
Delete races with CDN cache         Versioned keys; purge where needed; short private TTL
Duplicate like or queue message     Unique DB constraint; idempotent consumer
```

E1: A deleted or blocked account’s content must be filtered on feed reads, even if a cached
projection is stale.

## 8. SECURITY AND ABUSE

Use Cognito with OIDC-compatible sign-in; authorize every post and photo server-side. Keep S3 Block
Public Access enabled, use short-lived signed access, encrypt with KMS, and give tasks least-privilege
IAM roles. Apply WAF, per-account and per-IP rate limits, upload size/type checks, malware scanning,
and audit logs for moderation actions.

## 9. DEPLOYMENT AND CLOUD MAPPING

Host in one AWS region across three AZs: public subnets contain the ALB; private subnets contain
Fargate tasks; isolated subnets contain Aurora. Use VPC endpoints for S3 where appropriate. Put
infrastructure in Terraform or AWS CDK and deploy through a federated CI role.

```text
Role              AWS service
DNS               Route 53
Edge / media      CloudFront + WAF
API routing       Application Load Balancer
API compute       ECS Fargate
Identity          Amazon Cognito
Relational data   Aurora PostgreSQL, Multi-AZ
Photo objects     S3, versioning, Block Public Access
Async work        SQS + dead-letter queue + Lambda
Keys / secrets    KMS + Secrets Manager
Logs / metrics    CloudWatch; OpenTelemetry traces
```

Backups: Aurora point-in-time recovery plus scheduled cross-account backup copy; S3 versioning and
replication to a separate backup account. Define retention and deletion policy before launch.

```text
Data class   Store       Protection                         RPO     RTO     Restore test
Metadata     Aurora      PITR + cross-account backup         5 min   1 h     required
Photos       S3          versioning + backup-account copy    1 h     4 h     required
Config       Git + IaC   remote copy; rebuild from code      0       2 h     required
Secrets      Secrets     rotation and recovery procedure     0       1 h     required
```

Estimate costs with the AWS Pricing Calculator. Main drivers: S3 storage, CloudFront egress,
Aurora capacity, Fargate baseline, and log ingestion. Verify current regional availability, quotas,
pricing, service behavior, and published SLAs before rollout.

## 10. OPERATIONS

```text
SLI / SLO   API success rate >= 99.9% monthly; p95 latency < 300 ms (N1, N2)
Watch       Aurora connections and lag; queue age; worker errors; S3 and CDN egress; upload failures
Alert       SLO burn, sustained queue age, DB storage headroom, elevated 4xx/5xx
Rollout     Canary API tasks; expand-and-contract DB migrations; rollback on SLI breach
Runbooks    DB failover, queue DLQ replay, orphan cleanup, account/content takedown
```

## 11. CODE SKELETON

Framework-neutral Python; domain code depends on ports rather than AWS SDK calls.

```text
app/
  identity/       OIDC validation and account permissions
  posts/          post and feed use cases
  media/          upload authorization and photo lifecycle
  social/         follows, likes, comments
  adapters/
    postgres/     repositories and migrations
    s3/           presigned upload and object access
    sqs/          event publisher and worker consumer
  api/            HTTP routes, validation, RFC 9457 errors
```

## 12. EVOLUTION

At 10x, 500,000 uploads/day means `500,000 / 86,400 = 5.8` uploads/s average and
`5.8 x 10 = 58` peak. Revisit feed fan-out, Aurora write capacity, image-processing concurrency,
and CDN cache behavior. Add a feed projection only when measured query latency or database load
justifies it.

Export PostgreSQL data and S3 objects to preserve an exit path. Open questions: public versus
private accounts, retention and deletion policy, and whether video is a near-term requirement.
