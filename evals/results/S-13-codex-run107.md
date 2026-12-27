<!-- scenario: S-13 | agent: codex | variant: skill | run: 107
     date: 2026-12-27 | exit: 0 | seconds: 107 | skill: 7307e12
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 107, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 107.4, "skill_src": "skills/archwright", "skill_tree_sha256": "d399308ec4f846c3b13bfda76c26048d4e21610f10c886fd454e229625b2d3a5", "skill_version": "7307e12", "timestamp_utc": "2026-12-27T12:03:14Z", "variant": "skill"} -->

Greenfield design · standard depth · AWS

A modular monolith serves the API; clients upload photos directly to private S3.
SQS workers validate and resize uploads; CloudFront delivers the finished images.
Aurora PostgreSQL is the source of truth for users, posts, follows, and photo metadata.

Follows: REST, OpenID Connect, cache-aside media delivery, asynchronous job processing, and
least-privilege workload identity.

## 1. REQUIREMENTS AND NFRS

```text
ID  Type   Requirement                                  Target
F1  func   Create posts and follow accounts             Feed returns ready posts
F2  func   Upload, process, and view photos             Original and resized variants
F3  func   Like, comment, and delete posts              Owner and visibility checks
N1  avail  Serve API and media                          99.9% monthly
N2  latency Feed and API responsiveness                 p95 under 300 ms, excluding media
N3  secur  Protect private photos and user accounts     Auth, object checks, abuse limits
N4  durab  Recover posts and media                      RPO 5 min DB, 1 h media

A1: 20,000 daily active users; each views 20 photos and uploads 1 photo per day.
A2: Average original is 4 MB; viewed resized image averages 1 MB.
A3: Peak traffic is 3x daily average; photo views use the CDN.
A4: One AWS region, three Availability Zones; region-loss recovery is not required.
A5: Initial product limits each account to 500 follows and uploads to 20 MB.

Non-goals: video, live streaming, full-text search, and multi-region active-active writes.
```

## 2. NAPKIN MATH

```text
API reads       : 20,000 x 20 / 86,400 = 4.6 feed/photo requests/s average
                  4.6 x 3 = about 14 requests/s peak; a small container fleet is enough
Uploads         : 20,000 / 86,400 = 0.23 uploads/s average
                  0.23 x 3 = about 0.7 uploads/s peak; processing can run asynchronously
Original data   : 20,000 x 4 MB x 365 = 29 TB/year before replicas and versions
Photo delivery  : 20,000 x 20 x 1 MB = 400 GB/day; CDN caching is needed to reduce
                  repeated origin reads and speed up image delivery
Feed query      : at most 500 followed accounts per user (A5); indexed recent-post
                  reads are a reasonable first version, with a fan-out feed as a trigger
```

These are planning estimates, not AWS quotas or prices. Measure image sizes, CDN hit rate,
and feed query cost before setting capacity or a budget.

## 3. ARCHITECTURE

```text
Mobile / Web client
       │ 1 HTTPS API requests
       ▼
┌ API edge ─────────────────────
│ Route 53, CloudFront, WAF
└──────┬─────────────────────────
       │ 2 /api requests
       ▼
┌ API service ──────────────────
│ ECS Fargate tasks in 3 AZs
└───┬─────────┬───────────┬──────
    │ 3 SQL  │ 4 signed  │ 5 jobs
    ▼         │ upload    ▼
┌ Aurora ┐    │       ┌ SQS ──────┐
│ Postgres│   │       │ media work│
└────────┘    │       └────┬──────┘
              ▼            │ 6 read, transform, write
         ┌ S3 private ┐◀───┘
         │ originals  │
         │ derivatives│
         └─────┬──────┘
               │ 7 authorized image delivery
               ▼
          CloudFront ───▶ Client
```

Communication map: API tasks use IAM task roles to access Aurora, S3, and SQS. S3 upload
notifications enqueue processing jobs. Workers update photo status in Aurora after they
write validated derivatives. CloudFront serves media from S3; private media uses signed
URLs. AWS documents direct S3 uploads with presigned URLs and private CloudFront content
access using signed URLs or cookies. [S3 presigned uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html),
[CloudFront private content](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PrivateContent.html)

## 4. DATA MODEL AND API

```text
users(id, handle, created_at, status)
follows(follower_id, followed_id, created_at)       PK (follower_id, followed_id)
posts(id, owner_id, caption, visibility, created_at, deleted_at)
photos(id, post_id, owner_id, s3_key, status, width, height, checksum)
comments(id, post_id, owner_id, body, created_at, deleted_at)
likes(post_id, owner_id, created_at)                 PK (post_id, owner_id)

Indexes:
  follows(follower_id, followed_id)
  posts(owner_id, created_at DESC) WHERE deleted_at IS NULL
  comments(post_id, created_at, id)
  likes(post_id)

POST   /v1/uploads              -> 201 {photo_id, upload_url, expires_at}
POST   /v1/posts                -> 201 {post_id, status}
GET    /v1/feed?cursor=...      -> 200 {posts, next_cursor}
GET    /v1/posts/{id}           -> 200 | 404
POST   /v1/posts/{id}/likes     -> 201 | 204
DELETE /v1/posts/{id}/likes     -> 204
POST   /v1/posts/{id}/comments  -> 201 {comment_id}
DELETE /v1/posts/{id}           -> 204
```

Use cursor pagination with a bounded page size. The feed query reads recent posts from
followed accounts and filters for ready, non-deleted posts. Require an `Idempotency-Key`
for upload-intent and post creation. Return a consistent problem-details error body and
`429` with `Retry-After` for rate limits.

## 5. REQUEST FLOWS

Upload and processing:

```text
Client              API                 S3             SQS          Worker / DB
  │─ request upload ─▶│                  │                │               │
  │◀─ signed URL ─────│                  │                │               │
  │──── PUT photo ──────────────────────▶│                │               │
  │                  │                  │─ object event ─▶│               │
  │                  │                  │                │─ process ────▶│
  │                  │                  │◀─ derivatives ─────────────────│
  │                  │◀──────────────── status ready in DB ──────────────│
```

Feed read: API verifies the access token, queries recent posts for followed accounts,
checks post visibility, and returns a cursor. The client requests authorized image URLs;
CloudFront delivers the corresponding S3 object.

## 6. DECISIONS

```text
D1  Modular monolith on ECS Fargate
    Context   : A1 and A4 give modest API traffic and one-region hosting
    Options   : (a) ECS service  (b) split microservices on EKS
    Chosen    : (a)
    Because   : A1 estimates about 14 peak API requests/s; one deployable API avoids
                service-to-service calls and Kubernetes operations at this scale
    Gave up   : independent deployment and scaling of API modules
    Revisit if: separate teams need independent releases or one module drives most load

D2  Direct-to-S3 uploads with asynchronous processing
    Context   : A2 implies 29 TB/year of original uploads
    Options   : (a) stream uploads through API tasks  (b) signed S3 upload, SQS worker
    Chosen    : (b)
    Because   : direct upload keeps large file bytes off the API fleet; async work keeps
                image transforms out of the user request path
    Gave up   : upload completion is eventually reflected in post status
    Revisit if: processing lag exceeds 2 minutes at p95 or job volume needs separate pools

D3  Aurora PostgreSQL for social metadata
    Context   : users, follows, posts, likes, and comments need relational constraints
    Options   : (a) Aurora PostgreSQL  (b) DynamoDB with denormalized access patterns
    Chosen    : (a)
    Because   : A1 and A5 support indexed follower-to-post queries without a feed fan-out
                projection in the first version
    Gave up   : vertical write scaling and a more complex feed query as the graph grows
    Revisit if: feed p95 exceeds 300 ms after query/index tuning or follows exceed A5
```

## 7. FAILURE MODES

```text
Component       Copies / zones       Effect                      Mitigation
API tasks       multiple / 3 AZs     requests fail during loss    ALB health checks,
                                                                  replace tasks
Aurora          Multi-AZ             DB unavailable during        failover, bounded
                                    failover                     retries, restore drill
S3              managed service      uploads or reads fail        retry safely; keep
                                                                  bucket private
SQS / worker    queue + worker pool  processing backlog            scale on oldest age;
                                                                  dead-letter queue
CloudFront      managed edge         slower or failed image reads  origin health and
                                                                  cached public images
AWS region      one region           full service outage           accepted under A4
```

```text
Failure             User effect                    Detect / response
Worker crash        photo remains processing       age alarm; redrive idempotently
Duplicate S3 event  repeated transform attempt     unique photo job key; safe overwrite
Upload abandoned    unused pending row or object   expire intents and clean orphan files
Cache/CDN miss      more S3 reads and latency       watch hit ratio and origin errors
Bad deployment      API errors or broken posts     gradual rollout and rollback
```

```text
ID  Edge case                                      Handling
E1  Client retries after upload URL timeout         Idempotency key returns same intent
E2  Object upload succeeds but app disconnects      S3 event resumes processing; status is durable
E3  SQS delivers a job more than once               Worker checks photo state and uses stable keys
E4  User deletes a post while worker is processing  Worker checks state before marking ready
E5  Private post image URL is copied                Short-lived signed URL; authorization at issue
E6  Image has false extension or EXIF location      Inspect content, cap dimensions, strip metadata
```

## 8. SECURITY AND ABUSE

Use Cognito for sign-in with OIDC; verify tokens and enforce owner/visibility checks on
every object. Keep S3 buckets private, use short-lived signed access, encrypt data with KMS,
store secrets in Secrets Manager, and give each task a narrow IAM role. Apply WAF and
per-account/IP limits; cap upload size and dimensions; scan and strip image metadata.
Retain an audited takedown path for abusive content.

## 9. DEPLOYMENT AND CLOUD MAPPING

AWS mapping:

```text
Capability          AWS service
DNS / edge          Route 53, CloudFront
API protection      AWS WAF
Load balancing      Application Load Balancer
API hosting         ECS on Fargate, private subnets across 3 AZs
Sign-in             Amazon Cognito
Relational data     Aurora PostgreSQL, Multi-AZ
Photo storage       Private S3 buckets with versioning and lifecycle rules
Media delivery      CloudFront with signed access for private photos
Async work          S3 event notifications -> SQS -> ECS worker service
Secrets / keys      Secrets Manager, KMS
Logs / alarms       CloudWatch; OpenTelemetry tracing
Infrastructure      AWS CDK or Terraform, deployed by CI role federation
```

Run the ALB in public subnets and the API, worker, and database in private subnets.
Use security groups to restrict paths; use VPC endpoints where available to limit NAT
traffic. Keep dev, staging, and production isolated by account or environment. CloudFront
serves media; API containers do not proxy image bytes. ECS supports private-subnet
placement for containers. [ECS networking](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-configuration.html)

```text
Data             Backup / copy                     RPO       RTO       Recovery check
Postgres         Automated backups + PITR           5 min     1 hour    Restore drill
Originals        S3 versioning + cross-region copy  1 hour    4 hours   Sample restore
Derivatives      Rebuild from originals              1 day     4 hours   Reprocess sample
Infra config     Version control + IaC               0         2 hours   Rebuild environment
```

Costs are driven mainly by S3 storage, image egress, CloudFront requests, Aurora capacity,
and logs. Use the AWS Pricing Calculator with measured GB delivered and retention; verify
regional service availability, quotas, failover behavior, and current prices in AWS docs.
This is a one-region design with a separate-region media backup; region failover is not
automated.

## 10. OPERATIONS

```text
SLI / SLO  API success >= 99.9% per month; p95 API latency < 300 ms
Alerts     Error-budget burn, Aurora connections/latency, oldest SQS message age,
           upload failures, CloudFront origin errors, storage growth
Rollout    Deploy API and worker gradually; rollback on SLI regression
Runbooks   DB failover, stuck media queue, bad image release, leaked signed URL
Recovery   Quarterly restore drill; verify rows, sample images, and measured RTO
```

## 11. CODE SKELETON

Python-like pseudocode; deployment boundaries follow D1 and D2.

```python
def create_upload(user, request, db, s3, signer):
    validate_size_and_declared_type(request)
    photo = db.create_pending_photo(user.id, idempotency_key=request.key)
    key = f"original/{user.id}/{photo.id}"
    url = signer.put_url(bucket="private-originals", key=key, ttl_seconds=300)
    return {"photo_id": photo.id, "upload_url": url}

def process_photo(message, db, s3):
    photo = db.get_photo(message.photo_id)
    if photo is None or photo.status != "pending":
        return  # duplicate or deleted job
    image = s3.read(photo.s3_key)
    validate_image_content(image, max_bytes=20_000_000)
    variants = resize_and_strip_metadata(image)
    for size, content in variants.items():
        s3.write(f"derived/{photo.id}/{size}.webp", content)
    db.mark_ready_if_pending(photo.id, checksum=image.sha256)
```

## 12. EVOLUTION

At 10x users, first measure feed query latency, Aurora write pressure, CDN hit ratio,
and photo egress. If the feed query becomes the bottleneck, add a DynamoDB timeline
projection fed by SQS, with a hybrid policy for high-follower accounts. If image delivery
cost or latency dominates, tune rendition sizes, cache policy, and lifecycle retention.
Add a second-region API failover only when the required regional RTO/RPO justifies the
replication and operational cost.
