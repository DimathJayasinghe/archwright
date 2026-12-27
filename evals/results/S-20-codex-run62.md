<!-- scenario: S-20 | agent: codex | variant: skill | run: 62
     date: 2026-12-26 | exit: 0 | seconds: 151 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 62, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 150.7, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:51:47Z", "variant": "skill"} -->

Production plan

Follows: modular monolith, managed PaaS, PostgreSQL transactions for seat allocation,
transactional jobs for reminders, and gradual rollout.

Assumptions: one launch region; no special data residency or compliance requirements; a small team
without dedicated platform engineers. The traffic and retention figures below are planning inputs,
not measured workload. Verify service features, regional availability, limits, and pricing against
provider docs before choosing a plan.

## 1. Production requirements

```text
 F1  Members can browse gyms and classes and book or cancel a spot.
 F2  Concurrent bookings never exceed class capacity.
 F3  Images upload and serve without passing through the API.
 F4  Reminders arrive asynchronously; delay during email outages is acceptable.
 N1  Initial target: 99.9% monthly API availability (about 43 min downtime/month).
 N2  Booking writes: RPO <= 5 min; restore service within 4 h.
 N3  Keep a single Node.js modular monolith; no Kubernetes or microservices at launch.
 A1  20,000 members, 30 gyms, one launch region.
 A2  Typical day: 40% of members active, 5 API requests per active member.
 A3  Busy-hour peak is 6x the daily average.
 A4  1,000 image uploads/month, average 2 MB, kept for 3 years.
```

Non-goals: multi-region active-active, real-time chat, and analytics beyond operational booking
reports.

## 2. Napkin math

```text
 API requests : 20,000 x 40% x 5 = 40,000/day
 average rate : 40,000 / 86,400 = 0.46 requests/s
 busy peak    : 0.46 x 6 = about 2.8 requests/s
 10x peak     : about 28 requests/s; load test this before launch
 image growth : 1,000 x 2 MB = 2 GB/month; 2 x 36 months = 72 GB raw
 reminders    : even 10,000/month = 10,000 / 30 / 86,400 = 0.004/s average
```

The request rate does not justify sharding, a cache, or Kubernetes. The critical capacity test is
database behavior when a popular class is nearly full. Image storage is small; store files outside
PostgreSQL and serve them through a CDN.

## 3. Hosting model and architecture

Choose a managed PaaS for the Node API and worker, with managed PostgreSQL. A deploy creates a new
app version; health checks should keep unready instances out of service. Run at least two app
instances if the selected plan supports that, and confirm the database plan’s HA and backup
features. PaaS reduces server and patching work; it does not remove responsibility for migrations,
access control, backups, alerts, or incident response.

```text
 Member app / browser
       │ HTTPS: browse, book, cancel
       ▼
 CDN + DNS ──────────────── image reads ───────────────┐
       │                                               ▼
       ▼                                         Object storage
 Node.js API (PaaS) ── signed upload URL ──────── image writes
       │
       ├── booking transaction ──▶ Managed PostgreSQL
       │                              ├─ bookings and capacity
       │                              ├─ transactional reminder jobs
       │                              └─ audit and idempotency records
       │
       └── worker polls jobs ──▶ Email provider
```

Use one region close to the first gyms. Keep the database private to the app network, require TLS,
and configure a connection pool. The API writes the booking and reminder job in the same database
transaction. A worker sends due reminders and marks jobs complete; retries use a stable job ID.

## 4. Service selection

Scores are preliminary judgments using weights `fit 3, ops 2, reliability 2, cost 1.5,
portability 0.5, team 1`. They assume the team values low operational overhead and has no stated
cloud preference. Re-score after checking regions, plan details, and your team’s experience.

```text
Role: compute
Candidate        Fit  Ops  Rel Cost Lock Team   Total  Rating
Render PaaS        5    5    3    4    3    5    43.5  strong fit
AWS App Runner     4    4    4    4    3    2    37.5  acceptable
Cloud Run          4    3    4    4    3    2    35.5  acceptable
Top: Render PaaS = 5x3 + 5x2 + 3x2 + 4x1.5 + 3x0.5 + 5x1 = 43.5
Stops fitting when: required zone control or network integration is unavailable on the needed plan.

Role: relational database
Candidate            Fit  Ops  Rel Cost Lock Team   Total  Rating
Render Postgres        5    5    3    4    4    5    44.0  strong fit
AWS RDS PostgreSQL     5    3    5    3    5    2    40.0  strong fit
Neon Postgres          4    4    3    4    4    3    37.0  acceptable
Top: Render Postgres = 5x3 + 5x2 + 3x2 + 4x1.5 + 4x0.5 + 5x1 = 44.0
Stops fitting when: required HA, recovery, or compliance features are not available on the chosen plan.

Role: object storage
Candidate                Fit  Ops  Rel Cost Lock Team   Total  Rating
AWS S3                     5    4    5    4    4    2    43.0  strong fit
Cloudflare R2              4    4    4    4    3    2    37.5  acceptable
Render persistent disk     2    4    2    3    4    5    29.5  poor fit
Top: AWS S3 = 5x3 + 4x2 + 5x2 + 4x1.5 + 4x0.5 + 2x1 = 43.0
Stops fitting when: verify storage and egress costs if image volume grows well beyond A4.

Role: background jobs
Candidate                  Fit  Ops  Rel Cost Lock Team   Total  Rating
AWS SQS                      5    4    5    4    3    2    42.5  strong fit
Render Key Value (Redis)     4    4    3    4    4    5    39.0  acceptable
Postgres jobs table          3    3    3    5    5    5    36.0  acceptable
Top: AWS SQS = 5x3 + 4x2 + 5x2 + 4x1.5 + 3x0.5 + 2x1 = 42.5
```

Recommendation: Render for API and worker, Render PostgreSQL, PostgreSQL-backed jobs, S3-compatible
object storage, and a transactional email provider such as Amazon SES. PostgreSQL-backed jobs keep
booking and reminder creation atomic. The tradeoff is that job polling adds database load; measure
it and move to a managed queue if it becomes material. AWS SES and the storage bucket add a second
cloud account and credentials to operate.

Render documents private networking between its services and PostgreSQL, plus database backup and
recovery options; confirm the exact HA and recovery features on the plan you select.
[Render private networking](https://render.com/docs/private-network),
[Render Postgres backups](https://render.com/docs/postgresql-backups).
AWS documents App Runner as a managed app runtime; verify current region, plan, and deployment
behavior before choosing it over Render.
[AWS App Runner guide](https://docs.aws.amazon.com/apprunner/latest/dg/what-is-apprunner.html)

## 5. Failure modes and edge cases

```text
Component          Copies / zones     SPOF?  Response
DNS and region      provider / 1       yes    Accepted at 99.9%; document restore elsewhere.
API                 2+ / verify        no*    Health checks and restart; *if plan supports it.
PostgreSQL          primary + standby? yes*   Verify plan HA; test failover and reconnect.
Object storage      provider-managed   no*    Keep bucket private; verify durability and recovery.
Email provider      1                   yes    Queue reminders; retry with cap; alert on oldest job.
Deploy pipeline     one                 yes    Keep manual deploy steps and prior artifact available.
On-call engineer    one?                yes    Name a backup responder before public launch.
```

```text
Failure / edge case                  Handling
Two members claim last seat          Conditional capacity update in one DB transaction.
Client retries after timeout         Idempotency key returns the original booking result.
Reminder sent twice                  Stable job ID; worker records send result and deduplicates.
Class is cancelled or time changes   Cancel or reschedule pending jobs in the same workflow.
Local time crosses DST               Store UTC instant plus gym IANA time zone; test ambiguous times.
Upload is oversized or spoofed       Signed short-lived upload; size/type checks; scan before serving.
Worker or email provider is down     Keep jobs durable; capped backoff; alert on job age.
Gym member guesses another booking   Check gym and member authorization server-side on every request.
```

## 6. Data protection

Use PostgreSQL for gyms, members, classes, bookings, and reminder jobs. Enforce capacity in a
transaction, with a unique constraint for one active booking per member and class. Store times as
UTC instants and keep each gym’s IANA time zone for display and reminder scheduling.

Store images in a private object bucket. Issue short-lived signed upload URLs, validate uploaded
content, and remove abandoned uploads with a cleanup job. Do not store image bytes in PostgreSQL.

```text
Data             Backup / copy                         RPO       RTO    Test
Booking DB       PITR + daily export to separate       <= 5 min  <= 4 h Restore to staging
                 account with immutable retention
Images           Versioning or backup copy to          <= 1 day  <= 8 h Restore sample objects
                 separate account; lifecycle policy
App config       IaC and encrypted secrets backup      <= 1 day  <= 4 h Rebuild staging
Email history    DB job state + provider delivery logs <= 5 min  <= 4 h Replay a test reminder
```

This targets 3-2-1 protection: production copy, separate backup copy, and a copy in a different
account/storage boundary, with an immutable backup where supported. Confirm database PITR, backup
retention, object versioning, and restore time against the selected plans. Run a database restore
before launch and monthly after launch.

## 7. Readiness gates

```text
Gate                 Evidence required
Targets               Owner agrees to SLO, RPO, RTO, peak, and on-call coverage.
Load                  Staging passes 2x the 10x peak assumption (about 56 requests/s);
                      record the first bottleneck and database connection headroom.
Booking correctness   Concurrent requests cannot overbook a nearly full class.
Failure               Kill an API instance; exercise DB failover and email outage behavior.
Data safety           Restore PostgreSQL and sample images; time the restore.
Security              TLS, private DB access, least privilege, secrets outside source,
                      authorization checks, upload limits, dependency review.
Observability         Dashboards for API errors/latency, DB saturation, worker age,
                      upload errors, and email delivery failures; alerts reach a person.
Rollback              Prior app artifact can be redeployed; migration rollback is rehearsed.
Privacy               Confirm retention, deletion, member notices, and gym data access rules.
Cost                  Use vendor calculators; set budget alerts and a monthly owner review.
```

## 8. Go-live and cutover

1. **Foundation:** create production and staging environments, managed database, bucket, secrets,
   CI/CD, alerts, and DNS. Keep production credentials separate.
2. **Staging:** deploy the same artifact intended for production. Run readiness gates, exercise
   migrations, and restore a backup.
3. **Private production:** deploy API and worker; run synthetic browse, booking, cancellation, and
   reminder flows with test accounts.
4. **Limited launch:** onboard 2–3 gyms first. Watch booking errors, latency, database saturation,
   duplicate bookings, and reminder age for at least one busy class cycle.
5. **General launch:** add the remaining gyms in batches once the limited launch meets the agreed
   targets. Keep a named incident lead and freeze unrelated changes during launch.
6. **Rollback:** route traffic back to the previous app version if agreed error or latency limits
   are exceeded. Expand-and-contract migrations so old and new app versions can both run.
   Do not roll back by deleting bookings or replaying emails; those side effects need explicit
   recovery procedures.

Since the current app runs only on a developer laptop, seed production with verified gym and class
data rather than migrating development data. If any real member records already exist, export,
validate counts, and rehearse a secure import before cutover.

## 9. Operations and cloud mapping

```text
SLI / SLO       API success >= 99.9% monthly; p95 latency target agreed after staging baseline.
Alerts          5xx/error budget burn, DB connections and storage, worker oldest-job age,
                email delivery failures, upload errors, backup failure, certificate expiry.
Deploy          Automated build; staged rollout; rollback to prior artifact.
First month     Compare real peak with A2/A3, tune DB pool and instance count, restore drill,
                review alert noise and cost, then run a failover exercise.
```

Compact provider mapping if Render is unavailable or a cloud provider is required:

```text
Role          AWS                         Azure                         Google Cloud
Compute       App Runner or ECS Fargate   Container Apps                Cloud Run
PostgreSQL    RDS PostgreSQL              Azure Database for PostgreSQL  Cloud SQL for PostgreSQL
Images        S3 + CloudFront             Blob Storage + Front Door     Cloud Storage + Cloud CDN
Jobs          PostgreSQL jobs or SQS      PostgreSQL jobs or Service Bus PostgreSQL jobs or Cloud Tasks
Email         SES or external provider    external provider              external provider
```

Prices, quotas, SLAs, regional coverage, and exact HA/backup behavior are plan-dependent; verify
them in current provider docs and calculators. AWS choices give up some portability and require
more cloud operations than a PaaS deployment.

## 10. Decisions

```text
D1  Hosting model
    Context   : 20,000 members, about 2.8 peak requests/s under A1-A3.
    Options   : (a) managed PaaS  (b) cloud containers on ECS/Cloud Run
    Chosen    : (a) PaaS for API and worker
    Because   : the estimated peak is modest and the team has no stated platform staffing.
    Gave up   : finer network, zone, and deployment controls; confirm required options on plan.
    Revisit if: load test fails at about 28 requests/s or policy requires cloud-native hosting.

D2  Booking database
    Context   : class capacity must remain correct under concurrent booking (F2).
    Options   : (a) PostgreSQL  (b) a distributed NoSQL store
    Chosen    : (a) managed PostgreSQL
    Because   : a transaction and constraints can atomically protect a class’s remaining seats.
    Gave up   : horizontal write scaling; not indicated by the estimated launch load.
    Revisit if: measured writes or contention exceed one primary’s tested capacity.

D3  Reminder jobs
    Context   : email delay is acceptable, but booking and reminder creation must not split (F4).
    Options   : (a) PostgreSQL-backed jobs  (b) separate managed queue
    Chosen    : (a) jobs in the booking transaction
    Because   : job creation can commit with the booking without a distributed transaction.
    Gave up   : worker polling and extra DB writes.
    Revisit if: job polling raises DB load materially or backlog misses the reminder window.
```

Three inputs to confirm: peak simultaneous bookings per popular class; the monthly availability,
RPO, and RTO targets; and any required hosting region or data residency.
