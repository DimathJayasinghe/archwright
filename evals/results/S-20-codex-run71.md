<!-- scenario: S-20 | agent: codex | variant: skill | run: 71
     date: 2026-12-26 | exit: 0 | seconds: 120 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 71, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 120.2, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:56:23Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, Twelve-Factor app, transactional outbox,
idempotent consumers, least privilege, and SLO based operations.

## 1. Production requirements

- A1: Assume gyms and members are mainly in South Asia. Compare Singapore and
  Mumbai from real gym locations and choose the lower-latency region that meets
  residency requirements. The Region choice needs confirmation against those
  requirements.
- A2: 20,000 registered members does not define peak traffic. Planning estimate:
  2,000 daily active members × 5 requests/minute ÷ 60 = 167 average active
  requests/second during that busy minute. Plan for 2× headroom: 334 requests/s.
  This is a load-test target, not a prediction.
- N1: Start with one region across three availability zones. Set an initial
  monthly API availability target of 99.9% and p95 API latency under 300 ms,
  excluding email delivery. Agree these with the business before launch.
- N2: Booking must never oversell a class. Target database RPO ≤ 5 minutes and
  RTO ≤ 1 hour; prove these with restore and failover drills.
- N3: Keep bookings and reminders usable during an email outage; deliver late
  reminders when service recovers, while suppressing duplicates and canceled
  bookings.
- Non-goals: multi-region active-active, Kubernetes, microservices, and a cache
  until measurements show a need.

## 2. Napkin math

- Peak API planning rate: 167 req/s × 2 = 334 req/s.
- Member scale: 20,000 accounts across 30 gyms ≈ 667 members/gym on average.
  Actual distribution may be uneven; load tests should include a busy gym.
- Reminder volume: unknown. If every member gets one reminder daily, that is
  20,000/day ÷ 86,400 = 0.23 emails/s on average. Bursts before popular classes
  matter more; queue and rate-limit the sender.
- Image storage: unknown. Instrument average upload size and uploads/member/day.
  Use `members × uploads/day × average MB × 30` for monthly growth, then include
  replicas, versions, and egress in the cloud estimate.
- These figures do not size the database. Benchmark booking contention and
  realistic read/write mixes at 2× the measured launch peak.

## 3. Hosting model and production architecture

Use managed containers in one region. The load balancer routes HTTPS requests
to stateless Node.js containers; scale tasks on CPU and request latency, with a
minimum of two tasks in separate zones. A separate worker service consumes
reminder and image-processing jobs. Deploy a new container revision gradually,
with health checks and automatic rollback on failed health.

```text
 Members / Gym staff
          |
          | HTTPS
          v
  DNS + WAF + TLS
          |
          v
  Application Load Balancer
          |
          | private subnets, 2+ stateless API tasks
          v
  Node.js modular monolith  -----------> PostgreSQL
       |       |                           Multi-AZ
       |       |
       |       +--> SQS --> worker --------+--> email provider
       |                     |
       +--> S3 <-------------+
          images                 CDN for public assets
```

The app should remain a modular monolith. Keep booking, membership, class
scheduling, uploads, and notifications as modules in one deployable API until a
measured team or scaling need justifies a split.

## 4. Service selection

Initial AWS mapping: ECS Fargate for API and workers, RDS for PostgreSQL, S3 for
images, SQS for background work, SES for transactional email, and CloudFront
for public image delivery. AWS documents ECS service scaling and load-balanced
Fargate services; confirm regional availability and current pricing before
committing. [ECS services](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_services.html)

Scores are assumptions for this workload and team; weights are
fit 3, ops 2, reliability 2, cost 1.5, portability 0.5, team 1. Totals are
out of 50. “Self-run” means a small VM or equivalent operated by the team.

```text
Role: compute
Candidate                 Fit  Ops  Rel Cost Lock Team  Total
AWS ECS Fargate             5    3    4    3    4    3    38.5
Render web service          4    5    3    5    3    4    41.0
Self-run VM                 4    1    2    4    5    3    29.5

Role: PostgreSQL
Candidate                 Fit  Ops  Rel Cost Lock Team  Total
AWS RDS PostgreSQL           5    4    5    3    4    3    42.5
Render managed PostgreSQL    4    5    3    4    3    4    38.5
Self-run PostgreSQL VM       4    1    2    4    5    3    29.5

Role: object storage
Candidate                 Fit  Ops  Rel Cost Lock Team  Total
Amazon S3                    5    5    5    4    3    4    46.0
Cloudflare R2                4    5    4    4    3    3    40.0
Self-run object store        4    1    2    4    5    2    28.5

Role: queue
Candidate                 Fit  Ops  Rel Cost Lock Team  Total
Amazon SQS                   5    5    5    4    3    4    46.0
Redis-backed queue           4    3    3    4    4    4    35.5
Self-run RabbitMQ            4    2    3    4    4    2    32.0

Role: transactional email
Candidate                 Fit  Ops  Rel Cost Lock Team  Total
Amazon SES                   5    4    4    5    3    3    42.5
Postmark                     4    5    4    3    2    4    39.0
Self-run SMTP                2    1    1    3    5    1    19.5
```

Choices and stopping points:

- **Compute:** ECS Fargate is the AWS choice for private networking, workload
  identity, and a separate worker service. Render scores higher on simplicity;
  choose it instead if the team has no AWS operator and its current region,
  deployment, and database options meet the gates. Revisit if measured traffic
  stays well below the plan and AWS operations dominate team time.
- **Database:** RDS PostgreSQL supports the existing data model and managed
  backups/failover. AWS documents automated backups and point-in-time recovery;
  confirm the selected deployment’s behavior and recovery time in a drill.
  [RDS backups](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html)
  Revisit when the load test shows the primary cannot meet latency or booking
  throughput targets.
- **Images:** S3 handles uploads outside API instances. Use short-lived
  pre-signed URLs; validate type and size after upload, and keep private media
  private. [S3 pre-signed URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
  Revisit if transfer or delivery cost outgrows storage cost.
- **Jobs:** SQS separates reminders and image processing from requests. Standard
  queues can deliver duplicates and out of order, so consumers must be
  idempotent. [SQS standard queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html)
  Revisit if strict ordering becomes a product requirement.
- **Email:** SES fits transactional reminders, but new accounts start in a
  sandbox; request production access and configure bounce/complaint handling
  before launch. [SES production access](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)
  Revisit if deliverability support or product needs justify a dedicated provider.
- Verify all prices, quotas, regional availability, and service SLAs against
  current provider docs and a pricing calculator. Scores are not price quotes.

## 5. Failure modes and edge cases

Single point of failure pass:

```text
Component          Copies / zones       Failover                 SPOF?  Treatment
API                2+ / 2+              health checks            no     kill-task gate
PostgreSQL         primary + standby    managed promotion        no*    failover drill
SQS                managed / multi-AZ   provider                 no     DLQ and replay
Email provider     1 provider           none                     yes    reminders delayed
Region             1                    restore elsewhere        yes    accepted for N1
DNS / deploy       managed / pipeline   manual runbook           yes    document recovery
On-call knowledge  1+ named people      escalation               yes    second responder
```

`no*` means zone failure is covered; region loss is not. That region-wide risk
is accepted only while N1 remains 99.9% and the business accepts the RTO.

```text
Failure / edge case                Effect                   Handling
Two members take last spot         Oversell risk             Transactional conditional update
Client retries timed-out booking   Duplicate booking         Idempotency key + unique constraint
Reminder retries after send        Duplicate email           Delivery key + sent state
Booking canceled after enqueue     Stale reminder            Recheck booking before sending
Email outage or throttling         Delayed reminders         Backoff, DLQ, alert, replay
Upload has false extension         Unsafe or invalid image   Inspect bytes, cap size, scan
DST or venue timezone change       Wrong reminder time       Store UTC instant + venue timezone
Worker scheduled twice             Duplicate work            Idempotent consumer and lease
One gym has heavy usage            Hot tenant / noisy neighbor Per-tenant rate and load tests
```

## 6. Data protection

Use database automated backups with point-in-time recovery, plus encrypted
snapshots copied to a separate account with an immutable retention policy.
Keep S3 versioning enabled and replicate important image data to a separate
account or region. Treat the queue as rebuildable from database state.

```text
Data             Method                         Copies / places       RPO       RTO
PostgreSQL       PITR + encrypted snapshots     Multi-AZ + vault      <= 5 min  <= 1 h
Images           S3 versioning + replication    source + vault        <= 1 h    <= 4 h
Infrastructure   Version control + IaC          2 remotes             0         <= 4 h
Queue            Rebuild from database          source DB             n/a       <= 1 h
```

RPO/RTO values are targets to prove, not provider guarantees. Test a database
restore and object recovery before launch. Verify the whole backup path,
including keys and permissions.

## 7. Readiness gates

Do not open general signup until each gate has evidence and an owner:

```text
Gate             Evidence required
Targets          SLO, peak assumption, RPO/RTO, budget, region, privacy needs agreed
Load             Staging sustains 2x measured launch peak; bottleneck identified
Booking          Parallel last-seat attempt yields exactly one confirmed booking
Failure          Kill API task; exercise database failover and email outage
Data             Restore database; recover versioned image; record elapsed time
Security         TLS, secret manager, least privilege, tenant authorization checks
Uploads          Size/type limits, private bucket, orphan cleanup, metadata handling
Email            SES production access, domain authentication, bounce suppression, DLQ
Operations       Dashboards, alerts, named incident lead, runbooks, rollback rehearsal
Cost             Calculator estimate reviewed; budget alerts and spend owner set
Privacy          Data map, retention/deletion path, privacy notice and terms reviewed
```

## 8. Go-live and operations

1. **Foundation:** create separate production and staging accounts, infrastructure
   as code, CI/CD, secrets, network, logging, and budget alerts. Exit when a
   staging deploy works from the same immutable artifact used for production.
2. **Staging:** rehearse migrations, 2× load, task termination, database failover,
   queue replay, and restore. Roll back to the prior app image if a gate fails.
3. **Private production:** deploy production stack, verify synthetic booking,
   upload, email, and restore checks. Keep public signup disabled.
4. **Limited launch:** onboard 2–3 gyms for one week. Compare booking success,
   latency, reminder delivery, and support reports against targets. Pause new
   signups and roll back the app revision if error rate exceeds 1% for 5 minutes
   or booking integrity is uncertain.
5. **General launch:** add remaining gyms in waves, with a named incident lead and
   freeze unrelated changes on launch day. Keep the previous revision available;
   database changes must use expand-and-contract so app rollback remains safe.
6. **First month:** review real peak and email burst numbers, tune task and DB
   capacity, run another restore drill, and decide whether regional disaster
   recovery is worth its cost.

Watch request rate, 5xx rate, latency, CPU/memory, DB connections and locks,
queue age and DLQ depth, email bounce/complaint rates, and booking conversion.
Page on user-facing SLO breaches, not raw resource warnings alone. Keep email
outage graceful: bookings succeed, reminders queue, and support can inspect
delivery status.

## 9. Decisions

```text
D1  AWS managed containers in one region
    Context   : A1, A2, N1; current app is one laptop
    Options   : (a) PaaS such as Render  (b) AWS ECS Fargate
    Chosen    : (b), assuming a named AWS-capable operator
    Because   : private tasks, separate API/worker services, and zone placement
                give a clear growth path at the 334 req/s planning target
    Gave up   : simpler operations; more cloud setup and billing surfaces
    Revisit if: AWS operations slow delivery or measured load remains much lower

D2  PostgreSQL remains the booking source of truth
    Context   : N2; class capacity and bookings need atomic consistency
    Options   : (a) self-run PostgreSQL  (b) managed RDS PostgreSQL
    Chosen    : (b)
    Because   : booking invariants stay in PostgreSQL while backups and failover
                move off the laptop operator
    Gave up   : higher managed-service cost and provider-specific operations
    Revisit if: measured primary limits are reached or residency rules require

D3  Queue reminders and image jobs
    Context   : N3; slow email and image work must not block booking requests
    Options   : (a) synchronous API calls  (b) SQS plus idempotent workers
    Chosen    : (b)
    Because   : outages can delay work without losing the booking transaction
    Gave up   : eventual delivery and duplicate handling in consumers
    Revisit if: strict ordered delivery is required

D4  One region with recovery copies elsewhere
    Context   : N1 and N2
    Options   : (a) active-active regions  (b) one active region + restore plan
    Chosen    : (b)
    Because   : the stated 99.9% target does not yet justify active-active
                booking writes and their conflict handling
    Gave up   : region-level continuity during recovery
    Revisit if: business raises availability target or accepts a larger budget
```

### Sources

- [AWS Regions and Availability Zones](https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html)
- [Amazon ECS services](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_services.html)
- [Amazon RDS automated backups](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html)
- [Amazon S3 pre-signed URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
- [Amazon SQS standard queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html)
- [Amazon SES production access](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)
