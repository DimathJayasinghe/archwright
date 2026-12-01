<!-- scenario: S-13 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 657
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->

Mode: **Greenfield design with AWS mapping** · Standard depth

Use a modular backend, a relational database, and asynchronous image processing.  
Upload photos directly to object storage; deliver processed images through a CDN.  
The following is a hosting design; no AWS resources have been deployed.

**1. Requirements and assumptions**

- **F1:** Sign up, profiles, follow users, upload photos, chronological feed, likes, comments, deletion.
- **F2:** Public and followers-only photos; only processed images become visible.
- **N1:** Target 99.9% monthly API availability and p95 API reads below 300 ms, excluding image transfer.
- **N2:** Target 95% of valid uploads processed within 30 seconds.
- **N3:** Authorization changes stop new image access immediately; previously issued image URLs expire within 60 seconds. Downloaded copies cannot be revoked.
- **A1:** 100,000 daily users, 30 API requests and 100 image views per user daily; peak traffic is 10× average.
- **A2:** 20,000 uploads/day, averaging 5 MB original plus 1 MB of derivatives; retain for one year.
- **A3:** Small engineering team, one AWS region, TypeScript backend. Video, direct messaging, and algorithmic recommendations are outside the first release.

The core records are users, follow relationships, photos, likes, and comments. Access patterns are owner timelines, followed-user feeds, photo details, and ownership/privacy checks. These favor transactional metadata and separately stored image bytes.

**2. Capacity estimate**

```text
API traffic      100,000 × 30 / 86,400       ≈ 35 requests/s average; 350 peak
Image traffic    100,000 × 100 / 86,400      ≈ 116 requests/s average; 1,160 peak
Image delivery   10 million × 200 KB        ≈ 2 TB/day; 60 TB/month
Upload traffic   20,000 / 86,400 × 10        ≈ 2.3 uploads/s peak
Image storage    20,000 × 6 MB × 365         ≈ 44 TB after one year
Photo metadata   20,000 × 2 KB × 365         ≈ 15 GB/year before indexes
```

Image size and metadata size are additional planning assumptions. Storage excludes old object versions and backups; managed object-storage redundancy is not multiplied into logical capacity.

**Image delivery dominates bandwidth and likely cost.** API throughput is modest enough to start with one application and one relational database. Feed-query performance still needs load testing.

**3. Architecture**

```text
┌──────────────────────────────┐
│ Mobile / web clients         │
└──────────────────────────────┘
  │ 1. HTTPS API calls [sync]
  ▼
┌──────────────────────────────┐
│ Load balancer + backend API  │
└──────────────────────────────┘
  │ 2. Metadata / permissions [sync]
  ▼
┌──────────────────────────────┐
│ Relational database          │
└──────────────────────────────┘

Client ──3. Signed upload [sync]──▶ Private upload storage
Storage ╌╌4. Object event [async]╌╌▶ Queue
Worker ──5. Receive job [sync]────▶ Queue
Worker ──6. Read / transform [sync]▶ Upload storage / derivative storage
Worker ──7. Publish metadata [sync]▶ Database
Client ──8. Signed image GET [sync]▶ CDN ──9. Cache miss [sync]──▶ Derivative storage
Client ──0. Sign-in [sync]────────▶ Identity provider
```

The API contains modules for accounts, photos, social relationships, and feeds. The image worker runs separately so expensive or malicious images cannot consume API capacity.

**4. Data model and API**

Use PostgreSQL for metadata:

```text
users       id PK, auth_subject UNIQUE, handle UNIQUE
follows     follower_id, followed_id, status
            PK(follower_id, followed_id)
photos      id PK, owner_id FK, upload_key UNIQUE, source_version,
            status, visibility, created_at, deleted_at
variants    photo_id FK, source_version, size, object_key
            UNIQUE(photo_id, source_version, size)
likes       user_id FK, photo_id FK, PK(user_id, photo_id)
comments    id PK, photo_id FK, author_id FK, body, created_at
idempotency user_id, request_key, request_hash, response
            PK(user_id, request_key)
```

Index ready photos by `(owner_id, created_at DESC, id DESC)` and comments by `(photo_id, created_at, id)`. Use cursor pagination, not large offsets.

```text
POST   /uploads                 Create pending photo and signed upload form
GET    /photos/:id              Status, metadata, authorized image URLs
DELETE /photos/:id              Tombstone immediately; clean objects asynchronously
GET    /feed?cursor=...          Chronological followed-user feed
PUT    /users/:id/follow         Idempotent follow request
PUT    /photos/:id/like          Idempotent like
DELETE /photos/:id/like          Idempotent unlike
POST   /photos/:id/comments      Create comment with idempotency key
```

Ownership, follow approval, deletion, and publication use primary-database transactions. Feeds and displayed counts may lag; privacy checks must use current authorization state.

**5. Main request flows**

**Upload**

1. API authenticates the user, checks quota, and transactionally creates a pending photo.
2. API returns a short-lived signed upload form restricted to a server-generated key and size range.
3. Client uploads directly to the private upload bucket.
4. Object notification enters the processing queue.
5. Worker validates actual format, dimensions, and size; strips EXIF/GPS; generates derivatives.
6. Worker stores derivatives, then conditionally marks the photo ready.
7. Client polls photo status; ready photos enter feeds.

AWS supports direct uploads using presigned access. Treat these credentials as bearer secrets and keep them short-lived. [S3 presigned access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

**Read**

1. API queries followed users’ ready photos and checks visibility.
2. API returns metadata and short-lived signed image URLs.
3. Client fetches images through CloudFront; cache misses fetch private derivatives.

CloudFront supports signed URLs for private content. Configure origin access control so users cannot bypass it through S3. [CloudFront private content](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PrivateContent.html?linkId=63689705&sc_campaign=Docs&sc_channel=sm&sc_content=Docs&sc_country=Global&sc_geo=GLOBAL&sc_outcome=awareness&sc_publisher=LINKEDIN)

**Deletion**

Tombstone the database row first and stop issuing image URLs. A retryable cleanup job removes originals and variants. Existing URLs expire within N3’s window; cached copies and object versions require explicit retention/deletion handling.

**6. Key decisions**

```text
D1  Application structure
    Context   : Small team and about 350 peak API requests/s (A1, A3).
    Options   : (a) Modular monolith  (b) Independently deployed microservices
    Chosen    : (a), with a separate image worker.
    Because   : A3 has no independent-team deployment requirement.
    Gave up   : Independent scaling and releases for individual API modules.
    Revisit if: A module needs >5× the resources of others -> consider extraction.

D2  Metadata and feed
    Context   : Relationships, privacy checks, and transactional writes (F1, F2).
    Options   : (a) PostgreSQL with read-time feed  (b) DynamoDB with precomputed feeds
    Chosen    : (a).
    Because   : A1 implies about 350 peak API requests/s; validate indexed SQL first.
    Gave up   : Predictable constant-cost feed reads for very large follow graphs.
    Revisit if: Feed p95 exceeds 300 ms after tuning -> precompute feed entries.

D3  Media pipeline
    Context   : Large uploads and 2 TB/day delivery (A2).
    Options   : (a) Proxy images through API  (b) Direct upload, queue, worker, CDN
    Chosen    : (b).
    Because   : Keeps image transfer and processing outside N1's API latency budget.
    Gave up   : Immediate publication; retries and reconciliation are required.
    Revisit if: Processing p95 exceeds 30 s -> increase workers or optimize transforms.

D4  Hosting
    Context   : Small team, continuous API traffic, native image libraries (A1, A3).
    Options   : (a) ECS Fargate containers  (b) API Gateway and Lambda functions
    Chosen    : (a).
    Because   : A1 gives continuous traffic; API and worker can share container tooling.
    Gave up   : Scale-to-zero API economics; pay for minimum running capacity.
    Revisit if: API utilization stays below 10% for a month -> compare Lambda costs.
```

**7. Failure modes**

```text
Component       Failure / effect          Detection           Mitigation; residual risk
API / ALB       Task or AZ unavailable    Errors, health       Multiple AZs; brief retry errors
Database        Down or slow queries     Latency, connections Multi-AZ, timeouts; failover pause
Identity        Sign-in unavailable      Login failures       Validate cached JWT keys; no new login
Upload storage  Upload fails             Client error rate    Retry upload; pending rows expire
Queue           Delayed / duplicate jobs Age, duplicate count Idempotent workers; publication delay
Worker          Crash / malformed image  DLQ, job duration    Limits, retries, quarantine; rejection
CDN / storage   Image delivery fails     Image error rate     Client backoff; images unavailable
Authorization   Wrong visibility result  Access tests, audit  Central checks; URL expiry window
Telemetry       Missing logs or alerts   Synthetic heartbeat External probe; reduced diagnosis
```

S3 notifications are delivered at least once, so duplicate processing must be safe. Use a unique source object version, deterministic derivative keys, and a conditional publication transaction. Reconcile stale pending uploads to recover missed or delayed work. [S3 notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)

**8. Security and abuse**

Validate JWT issuer, audience, expiry, and signature. Enforce ownership and visibility on every metadata and image-URL request.

Keep upload and derivative buckets private. Enable upload versioning and bind processing to the exact version, preventing a reused upload credential from silently replacing a published source.

Apply per-user upload/storage quotas, request throttling, restricted CORS, decoded-pixel limits, image-processing timeouts, and report/block workflows. Keep originals quarantined; serve only sanitized derivatives. Use task IAM roles, encrypted transport/storage, managed secrets, and audit logs.

**9. AWS service mapping and hosting**

```text
Backend piece             AWS service                      Purpose
DNS and TLS               Route 53 + ACM                   Custom domains and certificates
User identity             Cognito User Pools               Registration and sign-in
Public API entry           Application Load Balancer + WAF HTTPS routing and edge filtering
API compute               ECS on Fargate                   Stateless application containers
Metadata                  RDS for PostgreSQL Multi-AZ      Transactions and relational queries
Originals / derivatives   Separate private S3 buckets      Durable image storage
Image delivery            CloudFront + S3 origin access    Cached, authorized image delivery
Processing queue          SQS Standard + dead-letter queue Buffer work and isolate failures
Image workers             ECS on Fargate                   Decode, sanitize, resize
Periodic reconciliation   EventBridge Scheduler + ECS task Recover stale jobs and clean uploads
Container registry        ECR                              Versioned application images
Secrets and identity      Secrets Manager + IAM + KMS      Credentials, roles, encryption keys
Monitoring and audit      CloudWatch + CloudTrail          Metrics, logs, alerts, audit
Infrastructure            AWS CDK / CloudFormation         Reproducible environments
```

Fargate runs containers without managing the underlying servers. [AWS Fargate documentation](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/getting-started-fargate.html)

Use one region near the primary audience, with two Availability Zones:

- Public subnets: load balancer.
- Private application subnets: at least two API tasks; workers scale with queue age.
- Private database subnets: RDS Multi-AZ, reachable only from application security groups.
- S3 gateway endpoint and selected private service endpoints; controlled outbound connectivity.
- Separate production and staging accounts, least-privilege deployment roles, and short-lived CI credentials.

Size minimum API capacity to survive losing one AZ; confirm this by load testing. Multi-AZ availability does not replace backups. Enable point-in-time recovery and test restores.

**Cost planning:** model roughly 60 TB/month of image delivery, storage growing to 44 TB after one year, database capacity, always-on API tasks, worker CPU, and authentication. A provisional budget envelope is **$5,000–$15,000/month**, not a quote; geography, delivery plans, retention, and discounts materially change it. Verify regional pricing, availability, and quotas before provisioning. NAT, logging, old object versions, and cross-zone traffic also need budgeting.

Portability comes from containers, PostgreSQL exports, and object storage; authentication and queue integrations require adapters.

**10. Operations and delivery**

Measure API availability/latency, upload-to-ready latency, queue age, image errors, database saturation, and cost per thousand images.

Alert on SLO burn, growing dead-letter queues, and sustained processing delays. Deploy immutable container images with health checks and rollback. Use backward-compatible database migrations before application changes.

Before launch, test duplicate events, worker crashes after object writes, deletion during processing, access revocation, AZ loss, and database recovery. Agree on regional-disaster recovery targets separately; this design does not provide automatic regional failover.

**11. Backend skeleton**

Assuming TypeScript:

```text
src/
  accounts/   photos/   social/   feed/
  workers/process-photo.ts
  ports/photo-repository.ts
  ports/object-store.ts
infra/
  network.ts  database.ts  storage.ts  services.ts  monitoring.ts
```

Illustrative processing contract:

```typescript
type PhotoJob = {
  photoId: string;
  key: string;
  versionId: string;
};

interface PhotoRepository {
  getPending(job: PhotoJob): Promise<PendingPhoto | null>;
  // Transaction: lock row, verify version + not deleted, insert variants, mark ready.
  publishIfPending(job: PhotoJob, variants: Variant[]): Promise<boolean>;
}

async function processPhoto(job: PhotoJob) {
  const photo = await photos.getPending(job);
  if (!photo) return; // Already published, deleted, or superseded.

  const source = await objects.readVersion(job.key, job.versionId);
  const variants = await sanitizeAndResize(source, {
    maxPixels: 40_000_000,
    timeoutMs: 20_000,
    stripMetadata: true,
  }); // D3: limits are proposed policy values.

  await objects.putDeterministicVariants(job, variants); // Retry-safe keys.
  await photos.publishIfPending(job, variants); // D2: atomic publication.
  // Acknowledge SQS only after successful handling.
}
```

Production code must add bounded I/O timeouts, retry with jitter, queue visibility extensions, validation, and cleanup of orphaned derivatives.

**12. Evolution**

At 10× traffic, expect roughly **3,500 peak API requests/s, 600 TB/month delivery, and 440 TB of retained images** under the same assumptions.

Optimize image formats and sizes first. Tune feed queries and introduce precomputed feed entries when measured latency justifies them; add caching or replicas only for identified bottlenecks. Add regions when user latency or recovery requirements demand them.

The decisions most worth confirming are target audience region, actual launch scale, retention, and whether followers-only images need revocation faster than 60 seconds.
