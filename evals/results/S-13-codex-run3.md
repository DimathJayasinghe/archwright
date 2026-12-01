<!-- scenario: S-13 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 152
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->

**Greenfield design + AWS mapping — standard depth**

Use a modular backend, a relational database, and separate image-processing workers.  
Upload photos directly to object storage; deliver resized images through a CDN.  
Run across two AWS Availability Zones. This is a hosting design, not a deployed environment.

**1. REQUIREMENTS AND NFRS**

Assumed scope:

- **F1:** Sign-up, profiles, photo uploads, captions, and deletion.
- **F2:** Follow users, browse a chronological feed, like photos, and comment.
- **F3:** Public and followers-only photos; only processed photos become visible.
- **N1:** Host on AWS, as requested.
- **N2:** Target 99.9% monthly API availability and p95 metadata responses under 300 ms, excluding client network time.
- **N3:** Target 95% of valid uploads ready within 30 seconds; enforce authorization on every metadata request.
- **A1:** 100,000 daily active users, 20 API requests/user/day, 10× peak traffic.
- **A2:** 20,000 uploads/day; 5 MB original plus 1 MB of generated variants per upload.
- **A3:** 100 image views/user/day, averaging 200 KB per delivered image.
- **A4:** One small engineering team, one primary region, typically 200 followed accounts/user.

Video, direct messaging, recommendation ranking, and regional disaster continuity are outside the initial scope.

**2. NAPKIN MATH**

```text
API requests: 100,000 × 20 / 86,400          ≈ 23/s average; 230/s peak
Uploads:      20,000 / 86,400               ≈ 0.23/s average; 2.3/s peak
Media growth: 20,000 × 6 MB                 = 120 GB/day; 43.8 TB/year
Delivery:     100,000 × 100 × 200 KB        = 2 TB/day; 60 TB/month
Bandwidth:    2 TB × 8 / 86,400             ≈ 185 Mb/s average; 1.85 Gb/s peak
Follow edges: 100,000 × 200                = 20 million, for active users alone
Photo rows:   20,000 × 365 × 1 KB assumed   ≈ 7.3 GB/year before indexes
```

Media storage and delivery dominate. Keep image bytes away from API servers and the database. The API load warrants a modest deployment; feed queries need realistic load testing because request count alone hides the cost of joining follow relationships.

Storage estimates are logical bytes. Database standby storage, backups, object versions, comments, and likes add overhead; do not multiply S3 logical storage by an assumed internal replication factor.

**3. ARCHITECTURE**

The core entities are users, follow relationships, photos, variants, likes, and comments. Main access patterns are photos by author, recent photos from followed accounts, and comments by photo.

```text
┌──────────────────────────────────┐
│ Mobile / web client              │
└──────────────────────────────────┘
    │ 1 HTTPS metadata requests, sync
    ▼
┌──────────────────────────────────┐
│ Load balancer + modular API      │
└──────────────────────────────────┘
    │ 2 authorized reads/writes, sync
    ▼
┌──────────────────────────────────┐
│ Relational metadata database     │
└──────────────────────────────────┘

Client ──3 signed upload, sync──▶ Private original-object store
Original store ╌╌4 event, async╌╌▶ Processing queue
Processing queue ╌╌5 job, async╌╌▶ Image worker
Worker ──6 variants + ready state, sync──▶ Object store + database

Client ──7 image GET, sync──▶ CDN ──8 cache miss, sync──▶ Variant store
Client ──9 sign-in, sync──▶ Identity provider
```

The API contains identity integration, profiles, social relationships, photos, and feed modules. Workers share the codebase but deploy separately so expensive image work cannot exhaust API capacity.

**4. DATA MODEL AND API**

Use PostgreSQL for relationships, transactions, and uniqueness constraints.

```text
Entity       Primary key                 Important indexes / constraints
users        id                          UNIQUE identity_subject
follows      follower_id, followee_id     reverse index on followee_id
photos       id                          (owner_id, created_at DESC, id DESC)
variants     photo_id, size               immutable object key
likes        photo_id, user_id            UNIQUE pair
comments     id                          (photo_id, created_at, id)
upload_keys  owner_id, idempotency_key     request hash + resulting photo_id
```

`photos` includes visibility, source object version, and status:
`pending → processing → ready | rejected`, plus a terminal `deleted` state.

```text
POST   /v1/uploads                  Create upload intent; return signed upload
GET    /v1/photos/:id               Status, metadata, authorized image URLs
DELETE /v1/photos/:id               Hide immediately; schedule physical deletion
GET    /v1/feed?cursor=...          Recent authorized photos; keyset pagination
PUT    /v1/follows/:userId          Idempotent follow
PUT    /v1/photos/:id/like          Idempotent like
POST   /v1/photos/:id/comments     Create comment
```

Use transactions for mutations and authorization-sensitive reads from the primary database. Media processing is asynchronous. Feed membership may change between pages; counters can be eventually consistent.

**5. REQUEST FLOWS**

```text
Upload
Client → API:       1 request upload intent with idempotency key
API → Database:     2 commit pending photo and fixed object key
API → Client:      return short-lived signed upload
Client → Storage:  3 upload directly
Storage → Queue:   4 object-created event
Queue → Worker:    5 process exact object version
Worker → Storage:  6 validate, strip EXIF, resize, write immutable variants
Worker → Database: 6 conditionally publish ready state
Worker → Queue:    acknowledge only after successful commit

Browse
Client → API:      1 request feed with access token
API → Database:    2 query followed authors; filter visibility and ready state
API → Client:      return metadata and short-lived signed media URLs
Client → CDN:      7 fetch image
CDN → Storage:     8 fetch variant on cache miss
```

Bind processing to an exact source version; repeated events must not publish a different upload. A deleted photo must never transition back to `ready`.

S3 notifications can arrive more than once and out of order, so worker idempotency is required. [AWS event documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)

**6. DECISIONS**

```text
D1  Application structure and hosting
    Context   : A1, A4; approximately 230 peak API requests/s
    Options   : (a) modular API on containers  (b) function per endpoint
    Chosen    : (a), managed containers
    Because   : A4 favors one deployment model and predictable SQL connection pools
    Gave up   : scale-to-zero economics and per-endpoint scaling
    Revisit if: idle compute dominates the bill -> evaluate functions

D2  Metadata and feed
    Context   : F2, F3 require relationships and authorization
    Options   : (a) PostgreSQL, feed on read  (b) DynamoDB, precomputed feeds
    Chosen    : (a)
    Because   : A1 is modest; A4 implies roughly 200 followed authors per feed
    Gave up   : feed reads become more expensive as follow counts grow
    Revisit if: tuned feed queries exceed 150 ms p95 -> materialize feed IDs

D3  Media pipeline
    Context   : A2 gives 120 GB/day of new media
    Options   : (a) API proxies and resizes uploads  (b) direct upload plus workers
    Chosen    : (b)
    Because   : image processing must not consume N2's API latency budget
    Gave up   : immediate publication; requires retries and reconciliation
    Revisit if: queue age exceeds 15 seconds -> scale workers and inspect bottlenecks

D4  Availability
    Context   : N2 requires 99.9% monthly API availability
    Options   : (a) single-zone deployment  (b) two zones with database standby
    Chosen    : (b)
    Because   : N2 allows only about 43 minutes of unavailability per 30 days
    Gave up   : additional database and always-on compute cost
    Revisit if: regional recovery becomes required -> add cross-region recovery
```

**7. FAILURE MODES**

```text
Component     Failure / effect        Detection          Mitigation; residual risk
API / zone    Tasks lost; errors      Health checks      Two zones, spare capacity; brief failures
Database      Down or slow            Errors, query p95   Failover, bounded pools; temporary outage
Upload store  Upload unavailable      Upload failures     Retry intent; upload remains pending
Queue         Delayed/duplicate jobs  Age, DLQ count      Idempotency, retries; delayed publication
Worker        Crash or bad image      Timeout/rejections Resource limits, DLQ; rejected upload
Publication   Wrong/stale event       State conflicts    Version checks; reconcile stuck intents
CDN           Miss surge or outage    Hit rate, 5xx       Immutable keys; delivery may degrade
Identity      Sign-in unavailable     Auth failures      Cached valid signing keys; no new login
Deletion      Cleanup partly fails    Tombstone backlog  Durable retry jobs; bytes remain temporarily
```

Use a scheduled reconciler for stale uploads, missing processing results, and unfinished deletion. Queue delivery alone is not the source of truth.

**8. SECURITY AND ABUSE**

- Validate identity tokens and enforce photo ownership, follow permissions, and deletion status server-side.
- Keep both object stores private. Generate upload credentials only for server-chosen keys, short lifetimes, and bounded sizes.
- Treat uploaded files as hostile: verify decoded formats, enforce pixel and resource limits, strip GPS/EXIF, and re-encode before serving.
- Rate-limit uploads, comments, and follows by account and IP; add reporting and moderation before public launch.
- Use workload roles, encrypted storage, managed secrets, and redacted logs.

CloudFront origin access control prevents bypassing the CDN through direct S3 access; signed URLs authorize private delivery. Existing URLs remain usable until expiry, so assume a maximum five-minute revocation window. [AWS private-content guidance](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/data-protection-summary.html)

**9. DEPLOYMENT AND CLOUD MAPPING**

```text
Backend piece              AWS service                         Purpose
DNS and TLS                Route 53 + ACM                      Domain and certificates
Identity                   Cognito User Pools                  Sign-up and sign-in
Public API entry           Application Load Balancer + WAF     Routing and traffic filtering
API containers             ECS on Fargate                      Stateless application
Image workers              ECS on Fargate                      Independently scaled processing
Container registry         ECR                                 Versioned application images
Relational metadata        RDS for PostgreSQL, Multi-AZ        Primary plus failover standby
Originals and variants     Private S3 buckets                  Durable media storage
Image delivery             CloudFront with S3 OAC              Edge caching and controlled access
Processing jobs            SQS Standard + dead-letter queue    Buffering and retry isolation
Reconciliation schedule    EventBridge Scheduler               Start maintenance tasks
Secrets and permissions    Secrets Manager + IAM roles         Credentials and least privilege
Monitoring and audit       CloudWatch + CloudTrail             Metrics, logs, alarms, audit
Infrastructure             AWS CDK / CloudFormation            Repeatable environments
```

Choose one region near the audience; provision the ALB across two public subnets, API and worker tasks across private subnets, and RDS in isolated database subnets. Allow database access only from application security groups. Use an S3 gateway endpoint and explicitly provision other service endpoints or controlled NAT egress.

Start with two API tasks, one per zone, sized so either can handle the tested peak. Autoscale workers using queue age and backlog. RDS’s Multi-AZ **DB instance** standby provides failover, not read scaling. [AWS RDS documentation](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZ.html)

Keep production and staging in separate AWS accounts. Deploy immutable images through CI using short-lived federated credentials.

**Budget model:** 60 TB/month delivered, 300 million image requests/month, and media storage growing by 3.6 TB/month. Delivery is likely the largest bill. As a sensitivity calculation only, an assumed effective delivery rate of $0.02–$0.10/GB yields $1,200–$6,000/month for delivery alone—not an AWS quote. Add storage, database, compute, requests, networking, and logs using current regional pricing.

Before provisioning, verify regional service support, Fargate quotas, database sizing, backup retention, network charges, and current prices. Containers and PostgreSQL remain portable; identity and event integrations require adapters.

**10. OPERATIONS**

Measure API success and latency, feed query duration, upload-to-ready time, queue age, dead-letter volume, CDN hit rate, and cost per delivered GB.

Page on sustained API errors or availability-budget burn; investigate queue age above 15 seconds and any dead-letter messages. Use bounded dependency timeouts and jittered retries only for idempotent operations.

Deploy with health-checked rolling releases and backward-compatible database migrations. Enable point-in-time database recovery, protect against accidental object deletion, and test restoration quarterly. Initial recovery targets: database RPO under five minutes and RTO under one hour for recoverable corruption, subject to restore testing.

**11. CODE SKELETON**

Assuming TypeScript; these are interfaces and critical boundaries, not a complete implementation.

```text
src/
  api/          routes, authentication, validation
  photos/       upload intents, visibility, deletion
  social/       follows, likes, comments
  feed/         chronological queries and pagination
  workers/      image processing, reconciliation, cleanup
  adapters/     PostgreSQL, S3, SQS, Cognito
infra/          CDK stacks
```

```typescript
interface PhotoRepository {
  createIntent(userId: string, key: string, requestHash: string): Promise<Intent>;
  getIntent(photoId: string): Promise<Intent>;
  publishIfCurrent(input: {
    photoId: string;
    sourceVersion: string;
    variants: Variant[];
  }): Promise<void>; // Transaction: insert variants + conditional ready state.
}

// D3: called only after authentication, quota and request validation.
async function createUpload(userId: string, key: string, hash: string) {
  const intent = await photos.createIntent(userId, key, hash); // Unique user/key.
  return objects.signBoundedUpload(intent); // Fixed key, size, expiry.
}

async function processPhoto(event: ObjectCreated) {
  const intent = await photos.getIntent(event.photoId);
  if (intent.status === "deleted") return;

  // D3: exact version, bounded decoding, deterministic variant keys.
  const variants = await images.validateAndResize(intent, event.version);
  await photos.publishIfCurrent({
    photoId: intent.id, sourceVersion: event.version, variants
  });
  // Queue adapter acknowledges here; failures retry, then enter the DLQ.
}
```

Adapters must implement deadlines, version binding, ownership checks, transaction rollback, and conditional publication. Add unique constraints for upload idempotency and likes; index ready photos by author and descending creation time.

**12. EVOLUTION**

At 10× usage, expect roughly 2,300 peak API requests/s and 600 TB/month of image delivery.

First optimize image sizes and CDN cache efficiency. Then tune feed queries and database indexes. Add read replicas for stale-tolerant reads when measured database pressure requires them; introduce precomputed feeds when fan-out-on-read misses its latency budget.

The decisions most sensitive to missing information are audience region, budget, and whether private-photo access must be revoked immediately. Immediate revocation requires authorization during media delivery rather than relying only on expiring URLs.
