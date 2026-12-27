<!-- scenario: S-13 | agent: codex | variant: skill | run: 101
     date: 2026-12-27 | exit: 0 | seconds: 119 | skill: 7b5437f
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "5c34faaea8c3e89a7271905ab5083dac50d2898ef8f1cbabcf488da8b183313a", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 101, "scenario": "S-13", "scenario_file_sha256": "f5beb0288473340bcc037c77d50bae34c17cec4a7ae04acd8f4fa7aae7cda1be", "seconds": 119.3, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "7b5437f", "timestamp_utc": "2026-12-27T11:05:12Z", "variant": "skill"} -->

Production plan

Follows: modular monolith, direct-to-object-storage uploads, asynchronous media processing, and a hybrid
feed. Assumptions below set the first deployment tier.

- Clients upload photos to S3 and receive resized versions through CloudFront.
- A stateless API on ECS Fargate handles accounts, posts, follows, and feed requests.
- Aurora PostgreSQL is the source of truth; SQS and workers handle slow media and feed work.

## 1. Production requirements

```text
 ID  Requirement                                  Target
 F1  Create posts, follow accounts, read feeds    Feed API p95 < 300 ms
 F2  Upload photos and retrieve renditions        Upload-init p95 < 200 ms
 F3  Make new posts visible to followers          p95 within 30 seconds
 N1  Keep core API available                     99.9% per month
 N2  Protect acknowledged post metadata           RPO <= 5 minutes
 N3  Keep photo files private by default          Auth check before URL issue

 A1  Initial scale: 100,000 daily active users; one AWS region
 A2  Each active user reads 5 feeds and uploads 1 photo per day
 A3  Each feed returns 20 photos; delivered rendition averages 300 KB
 A4  Average original photo is 4 MB; retain originals and renditions
 A5  Small product team; no separate platform team
```

Non-goals: video, live messaging, full-text photo search, multi-region active-active writes,
and ranking beyond chronological order. Confirm privacy, retention, and data residency requirements
before launch.

## 2. Napkin math

```text
 Feed reads       : 100,000 x 5 / 86,400 = 5.8/s average; x5 peak = 29/s
 Photo impressions: 100,000 x 5 x 20 / 86,400 = 116/s average; x5 = 580/s
 Uploads          : 100,000 / 86,400 = 1.2/s average; x5 = 5.8/s
 Original storage : 100,000 x 4 MB x 365 = 146 TB/year, before replicas/backups
 Image egress     : 10,000,000 x 300 KB = 3 TB/day, before cache effects
```

The API and metadata load are modest at this tier. Photo delivery and storage dominate capacity and
cost, so uploads bypass the API and image reads go through a CDN. The storage estimate assumes
all originals are retained for a year; lifecycle and deletion policies can change it substantially.

## 3. Architecture

```text
 Mobile / web clients
    │ 1 HTTPS API calls
    ▼
 Route 53 ──▶ CloudFront + AWS WAF ──▶ ALB (public subnets, 2+ AZs)
    ▲                    │                    │
    │ 5 photo reads      │ 2 cached renditions
    │                    ▼                    ▼
    │               Private S3          ECS Fargate API
    │                    ▲                │       │
    │                    │ 3 direct       │ 4     │ 5
    │                    │ upload         ▼       ▼
    │                    │                SQS   Aurora PostgreSQL
    │                    │                 │
    │                    │                 ▼
    └────────────────────┴────────── ECS worker tasks
                                      │ 6 resize / validate
                                      └──────────────▶ S3
```

1. API calls are synchronous through CloudFront, WAF, ALB, and the API.
2. Clients fetch authorized renditions from CloudFront; S3 is the private origin.
3. API issues short-lived presigned upload URLs; photo bytes go client-to-S3.
4. API writes post and follow metadata to Aurora.
5. API queues media and feed work in SQS; it does not wait for processing.
6. Workers validate uploads, strip location metadata, create renditions, and update status.

## 4. Data model and API

```text
users(id, handle, created_at, status)
follows(follower_id, followee_id, created_at)
  PK (follower_id, followee_id); reverse index on followee_id
posts(id, owner_id, caption, created_at, status)
photos(id, post_id, object_key, rendition_keys, checksum, status)
feed_items(user_id, created_at, post_id)
  PK (user_id, created_at, post_id); bounded, derived timeline
```

Aurora PostgreSQL stores users, follows, posts, and photo metadata. Feed items are a rebuildable,
chronological read model. Feed reads hydrate post metadata and filter deleted or unauthorized content.

```text
POST /v1/uploads             -> upload id, presigned URL, required headers
POST /v1/posts               -> create post referencing completed upload
GET  /v1/feed?cursor=...     -> page of posts and authorized rendition URLs
POST /v1/users/{id}/follow   -> follow; idempotent
DELETE /v1/users/{id}/follow -> unfollow; idempotent
DELETE /v1/posts/{id}        -> soft-delete, then purge files asynchronously
```

Use opaque cursors, request idempotency keys for post creation, and conditional state changes for
upload completion. Return `429` with `Retry-After` when rate limited. A post is visible only after
its upload is validated and its metadata is marked ready.

## 5. Request flows

```text
Upload:
Client -> API: request upload slot
API -> Aurora: create pending upload row
API -> Client: return short-lived S3 presigned URL
Client -> S3: upload original directly
S3 -> SQS: enqueue object-created event
Worker -> S3: validate, strip metadata, create renditions
Worker -> Aurora: mark photo ready
```

```text
Publish:
Client -> API: create post with idempotency key
API -> Aurora: transactionally create post and outbox event
Outbox worker -> SQS: publish feed fan-out event
Feed worker -> Aurora: insert feed items idempotently
API -> Client: return post status
```

```text
Read feed:
Client -> API: request page
API -> Aurora: read feed item ids and hydrate metadata
API -> Aurora: check current visibility / block state
API -> Client: return posts and short-lived rendition URLs
Client -> CloudFront -> S3: fetch authorized photo bytes
```

## 6. Decisions

```text
D1  Modular monolith on ECS Fargate
    Context   : A5; core API and product domains share a release cadence
    Options   : (a) modular monolith  (b) independent microservices
    Chosen    : (a)
    Because   : A1 and A2 yield about 29 peak feed reads/s; no independent scaling
                requirement justifies distributed service boundaries
    Gave up   : independent deploys for media and feed domains
    Revisit if: a domain needs separate on-call or sustained 10x its current load

D2  Direct S3 upload and CloudFront delivery
    Context   : A3 and A4 make photo bytes the dominant traffic and storage
    Options   : (a) proxy files through API  (b) presigned S3 upload, CloudFront reads
    Chosen    : (b)
    Because   : API avoids carrying up to 3 TB/day of rendition delivery (A3)
    Gave up   : more upload lifecycle states and orphan cleanup
    Revisit if: private-content authorization cannot be represented safely at URL issuance

D3  Aurora PostgreSQL metadata and derived feed
    Context   : follows, posts, and feed pages need indexed queries and transactions
    Options   : (a) PostgreSQL  (b) DynamoDB-first data model
    Chosen    : (a)
    Because   : A1's 29 peak feed reads/s and 5.8 peak uploads/s fit a relational starting
                point; follow and post updates benefit from transactions
    Gave up   : less effortless partition-level scale than a key-value model
    Revisit if: measured database saturation persists after indexing and read-model tuning

D4  SQS for media and feed jobs
    Context   : F3 permits asynchronous feed visibility; resizing is outside request latency
    Options   : (a) synchronous processing  (b) SQS queues with idempotent workers
    Chosen    : (b)
    Because   : F2 has a 200 ms upload-init target while photo processing is multi-step
    Gave up   : eventual completion and duplicate delivery handling
    Revisit if: queue age routinely exceeds F3's 30-second visibility target
```

## 7. Failure modes

```text
Component           Copies / zones    Failure              Effect / mitigation
DNS / CloudFront    Managed / global  Edge outage           API fallback DNS; origin protected
ALB                 Managed / 2+ AZs  Zone loss             Route to healthy targets
ECS API             2+ tasks / 2+ AZs Task or zone loss     Replace tasks; health checks
Aurora              Multi-AZ          Failover / slow DB     Reconnect; bounded retries
SQS                 Managed           Backlog / duplicates   DLQ, idempotent consumers
S3                  Managed           Upload or read failure Retry upload; alert on errors
Worker              2+ tasks          Bad image / crash      Retry, quarantine, DLQ
Region              1                 Region outage          Accepted for N1; restore elsewhere
```

SPOF pass: regional outage remains a single point of failure. This is accepted for the initial 99.9%
target; no cross-region failover is designed. Validate multi-AZ placement and service behavior in
the selected region.

```text
Edge case  Risk                         Handling
E1         Upload succeeds, DB update fails  Reconcile pending rows and orphan S3 objects
E2         User deletes a post              Filter immediately; purge renditions asynchronously
E3         Duplicate or reordered SQS work  Idempotent state transitions and dedupe keys
E4         Viral post causes hot reads       CloudFront caching, request coalescing, DB limits
E5         Unfollow races with feed fan-out  Check current follow/block state on read
```

## 8. Security and abuse

Require OIDC-based user authentication, server-side ownership checks, private S3 buckets, TLS,
encryption at rest, task roles with least privilege, Secrets Manager, upload size/type validation,
malware scanning, location metadata stripping, per-account/IP limits, and audited deletion tools.

## 9. Deployment and cloud mapping

| Role | AWS service |
|---|---|
| DNS and edge | Route 53, CloudFront, AWS WAF |
| API ingress | Application Load Balancer |
| API and workers | ECS Fargate |
| Metadata | Amazon Aurora PostgreSQL, Multi-AZ |
| Photo objects | Amazon S3, Block Public Access, versioning |
| Async processing | Amazon SQS, dead-letter queues |
| Secrets and encryption | Secrets Manager, AWS KMS |
| Logs and metrics | CloudWatch, CloudTrail |
| Infrastructure and deploy | AWS CDK or CloudFormation; ECR and a CI pipeline |

ECS Fargate services can use an Application Load Balancer; place tasks in private subnets and expose
only the ALB. [AWS ECS load balancing](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-load-balancing.html)
CloudFront supports signed URLs and cookies for private content; keep the S3 origin private.
[AWS CloudFront private content](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PrivateContent.html)
SQS-triggered Lambda is available; this design uses ECS workers where image-processing dependencies or
longer jobs make containers a better fit.
[AWS Lambda with SQS](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html)

```text
Data class        Store              Backup / copy                  RPO   RTO   Tested
Metadata          Aurora             PITR + encrypted vault copy     5 m   1 h   Gate
Photo objects     S3                 Versioning + cross-account copy 1 h   4 h   Gate
Feed read model   Aurora             Rebuild from posts/follows      n/a   4 h   Gate
Config            Git + IaC          Separate remote                 0     2 h   Gate
Secrets           Secrets Manager    Recovery procedure + rotation   0     1 h   Gate
```

Use an isolated backup account with a protected or immutable copy. These RPO/RTO values are design
targets, not AWS guarantees; verify provider behavior and test restores. Cost is driven mainly by
S3 storage, CloudFront egress, Aurora capacity, and backup copies. Price the selected region and
retention in the AWS Pricing Calculator; the assumptions do not fix enough detail for a useful bill.

## 10. Operations

```text
SLIs / SLOs:
- API availability and p95 latency: 99.9% monthly; feed p95 < 300 ms
- Upload-init p95 < 200 ms; post-to-feed visibility p95 < 30 seconds
- Track CloudFront hit ratio, S3 errors, DB connections/CPU, queue age and DLQ depth

Alerts:
- API error budget burn, feed latency, DB saturation, oldest SQS message,
  upload validation failures, unexpected egress or storage growth

Rollout:
- Local -> staging -> limited production traffic -> general launch
- Use backward-compatible expand/migrate/contract DB changes and reversible ECS deployments
- Before launch, prove 2x assumed peak, task/zone failure, DB failover, and a timed restore
```

## 11. Code skeleton

No application stack was supplied. Start with one TypeScript API/worker repository:

```text
src/
  modules/
    accounts/     routes, domain, repository
    social/       follows, blocks
    posts/        create, delete, visibility
    media/        upload state, S3 adapter, processing worker
    feed/         query, fan-out worker
  platform/
    auth/         OIDC verification
    db/           migrations, transaction boundary
    queue/        SQS adapters and idempotency
infra/
  app-stack.ts    VPC, ALB, ECS, Aurora, S3, SQS, CloudFront, alarms
```

Keep domain code behind repository and queue interfaces. The media worker consumes SQS messages with
bounded retries and sends poison messages to a DLQ (D4).

## 12. Evolution

At 10x, the rough arithmetic becomes 290 peak feed reads/s, 58 peak uploads/s, and 30 TB/day of
rendition delivery. First remeasure CloudFront hit ratio, S3/CloudFront spend, Aurora saturation,
and queue age. If the database is the measured bottleneck, partition feed reads or move the feed
read model to DynamoDB; if media spend dominates, tune rendition sizes, cache policy, and retention.
Add a second region only when a stated RTO or residency requirement makes the current regional
recovery plan insufficient.

This is a design, not a live AWS deployment. The workspace is empty and this session has read-only
filesystem access, so there is no app or infrastructure to deploy and I cannot provision AWS
resources here. To make it live, provide an application repository and an AWS deployment context
(account, region, and approved credentials or pipeline).
