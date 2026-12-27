<!-- scenario: S-20 | agent: codex | variant: skill | run: 32
     date: 2026-12-26 | exit: 0 | seconds: 162 | skill: 6cb5adf
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 32, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 161.7, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:37:19Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
# Fitness class booking: production plan

Mode: Production plan. Depth: standard. Scale tier: launch, 30 gyms and 20,000 members.
Platform recommendation: Google Cloud, assuming you have no existing cloud commitment.

**Summary**

- Run the Node.js API as a managed container service, with PostgreSQL as the source of truth.
- Keep bookings transactional; send reminder and confirmation emails asynchronously.
- Launch in stages, and open general access only after booking spikes, database recovery, and rollback are proven.

Follows: C4 container view, Twelve-Factor App, conditional database updates, transactional outbox,
idempotent consumers, 3-2-1 backups, SLOs, and staged canary rollout.

## 1. Production requirements

```text
ID   Type       Requirement                                 Target
F1   booking    Browse classes and book or cancel a spot    Correct capacity under contention
F2   media      Upload and serve gym or class images         Private uploads; public delivery via CDN
F3   reminder   Send booking confirmation and reminders      Async; delay visible to operations
N1   availability Booking API availability                   99.9% monthly (about 44 min downtime)
N2   latency    Booking response under launch spike          p95 < 500 ms
N3   correctness Never book beyond a class's capacity         Enforced by one DB transaction
N4   recovery   Recover booking records                       RPO <= 5 min; RTO <= 1 hour (targets)
N5   security   Protect member and gym data                   TLS, least privilege, audited access
```

Assumptions:

- **A1:** 20,000 members, 30 gyms, and 3 bookings per member per week.
- **A2:** At a popular opening, 200 members per gym try within 10 seconds:
  `30 gyms x 200 / 10 s = 600 booking requests/s`.
- **A3:** Booking and index data average 500 bytes per booking for rough storage planning.
- **A4:** Gyms are in one geographic area and can use one cloud region. Choose the region after
  confirming residency and latency requirements.
- **A5:** The team wants managed services and does not have a dedicated platform on-call rotation.

Non-goals for launch: multi-region active-active writes, Kubernetes, and a separate service for each
business domain.

## 2. Hosting model and how it runs this app

Use **Cloud Run** for the API and a separate worker service. Cloud Run starts container instances
to handle requests, scales them with request load, and allows minimum and maximum instance settings.
Set a nonzero minimum for the API if cold starts hurt the booking flow, and cap the maximum so a
traffic spike cannot create an uncontrolled number of database connections. Tune concurrency against
the Node.js process and connection pool. [Cloud Run autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling)

Deploy a new container revision to staging, then shift a small share of production traffic to it.
Cloud Run’s regional behavior and availability should be verified against the chosen region and
service configuration before launch. Use a regional Cloud SQL PostgreSQL instance with HA; its
standby is in another zone, and provider documentation describes failover as roughly 60 seconds,
with existing database connections dropped and needing to reconnect. [Cloud SQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability)

Keep the API stateless: uploads go to object storage and reminder work goes to a queue. You still own
application correctness, authorization, migrations, secrets, limits, backups, monitoring, and incident
response.

## 3. Service selection

Scores are assumptions for a small team with no stated cloud preference. Criteria weights:
fit 3, operations 2, reliability 2, cost 1.5, portability 0.5, team familiarity 1.
Totals are out of 50; provider pricing, quotas, regions, and SLAs must be verified before purchase.

```text
Compute: Node.js API containers
Candidate              Fit Ops Rel Cost Lock Team Total
Google Cloud Run         5   4   4    4    3    3  41.5
Azure Container Apps     5   4   4    4    3    2  40.5
AWS ECS Fargate          5   4   4    3    3    3  40.0
Chosen: Cloud Run. Stops fitting when measured steady usage makes its
resource-second cost materially worse than committed container capacity.

Database: relational transactions and booking capacity
Candidate              Fit Ops Rel Cost Lock Team Total
Google Cloud SQL PG      5   4   4    3    4    3  40.5
AWS RDS PostgreSQL       5   4   4    3    4    3  40.5
Supabase PostgreSQL      5   4   3    4    3    4  40.5
Chosen: Cloud SQL, tie-broken for same-cloud operations with Cloud Run.
Stops fitting when the load test misses latency due to database CPU,
lock waits, or connections after right-sizing and query tuning.

Object storage: uploaded images
Candidate              Fit Ops Rel Cost Lock Team Total
Google Cloud Storage     5   4   5    4    4    3  44.0
AWS S3                   5   4   5    4    4    2  43.0
Azure Blob Storage       5   4   5    4    4    2  43.0
Chosen: Cloud Storage. Stops fitting if residency, image processing, or
egress requirements need a different delivery or storage design.

Queue: confirmations and reminders
Candidate              Fit Ops Rel Cost Lock Team Total
AWS SQS                  5   4   5    5    3    2  44.0
Google Cloud Tasks       5   4   4    4    3    3  41.5
Google Pub/Sub           4   4   4    4    2    2  37.0
Chosen: Cloud Tasks for scheduled HTTP work and retries. Stops fitting
if workflows need durable event replay or multiple independent consumers.

Email delivery
Candidate              Fit Ops Rel Cost Lock Team Total
Postmark                 5   5   4    3    3    4  43.0
SendGrid                 5   4   4    3    2    3  39.5
Amazon SES               4   3   3    5    3    3  36.0
Chosen: Postmark, subject to sender-domain setup, privacy review, and
delivery checks. Stops fitting if required regional or contractual terms
are unavailable.
```

Cloud Tasks delivers work at least once, so handlers must be idempotent. It also does not promise
precise delivery timing, so treat reminder times as targets and monitor queue age. [Cloud Tasks overview](https://docs.cloud.google.com/tasks/docs/dual-overview)

## 4. Production architecture

```text
Member app / gym staff
       │
       │ 1. HTTPS API calls (sync)
       ▼
Cloud Load Balancing + WAF
       │
       │ 2. Route request (sync)
       ▼
Cloud Run: Node.js API ───────────────► Cloud SQL PostgreSQL HA
       │                                  bookings, classes, outbox
       │ 3. Signed upload URL (sync)             │
       ▼                                         │ 4. Outbox relay
Cloud Storage ◄── 5. Direct image upload         ▼
       │                                    Cloud Tasks
       │ 6. CDN image delivery                    │
       ▼                                         │ 7. Retryable HTTP work
Member app / gym site                             ▼
                                           Cloud Run worker ──► Postmark
```

Store class start instants in UTC plus the gym’s IANA time-zone name. Keep the booking transaction
inside PostgreSQL: conditionally increment the booked count only when it remains below capacity,
insert the booking, and write an outbox row. A unique `(class_id, member_id)` constraint prevents
duplicate active bookings.

## 5. Failure modes and edge cases

```text
Component        Copies / zones       SPOF?  Handling
Cloud Run API    Managed, regional    No*    Health checks; bounded max instances
Cloud SQL        Primary + standby    No*    Regional HA; reconnect after failover
Cloud Storage    Managed              No*    Versioning and separate backup copy
Cloud Tasks      Managed              No*    Retry; idempotent worker; monitor queue age
Postmark         One provider         Yes    Queue holds work; reminders may be delayed
Cloud region     One region           Yes    Accepted at 99.9%; restore elsewhere
On-call owner    Name a primary and
                 backup               Yes    Runbooks and backup responder required
* Verify service configuration and provider terms before launch.
```

```text
#   Failure / edge case                 Effect                         Handling
1   Popular class booking spike         Lock waits or timeouts          Conditional update; load test hot rows
2   Two members take last spot          Possible oversell if split      One conditional update transaction
3   Client retries after timeout        Duplicate booking               Idempotency key plus unique constraint
4   Class cancelled after reminder queued Stale email                   Recheck booking and class before send
5   Task delivered twice                Duplicate email                 Unique notification key; idempotent worker
6   Email provider outage               Late reminders                   Retry with cap; alert on oldest task
7   Cloud SQL zone failover             Brief booking interruption       Reconnect pool; retry idempotently
8   Oversized or false image upload     Cost or unsafe content           Size/type checks; private bucket; scan
9   DST or gym timezone change          Wrong reminder time              Store UTC instant and venue time zone
10  One gym changes capacity            Inconsistent availability        Audit change; never below active bookings
```

Residual risk: a regional outage stops booking until recovery in another region. Multi-region failover
is not part of the launch target.

## 6. Data protection

```text
Data             Backup                         Copies / places             RPO       RTO     Tested
Bookings/users   Cloud SQL PITR + daily export  HA zones + locked backup    <= 5 min  <= 1 h  Restore drill
Images           Versioning + daily copy        Primary + separate project  <= 24 h   <= 4 h  Sample restore
Infrastructure   IaC in remote version control  Two remote copies           0         <= 2 h  Rebuild staging
Secrets          Secret Manager; rotate keys    Managed, access audited     N/A       <= 1 h  Recovery procedure
```

Cloud SQL documents synchronous replication for regional HA and a typical PITR recovery point of
five minutes or less in its recovery guidance; treat these as design inputs, then verify current
provider terms and prove your own recovery times. [Cloud SQL HA and recovery](https://docs.cloud.google.com/sql/docs/postgres/high-availability)

Keep an immutable database export in a separate project with restricted deletion rights. A backup is
not proven until a restore succeeds and the team checks booking counts and application behavior.

## 7. Readiness gates

```text
Gate                 Required evidence
Targets              SLO, RPO/RTO, region, expected 600 req/s peak agreed
Load                 Staging sustains 1,200 req/s (2x A2) with p95 < 500 ms
Booking correctness  Concurrent last-seat attempts produce exactly one success
Failure              API instance kill, DB failover, email outage exercised in staging
Data                 Backup enabled; restore timed; migration rehearsed on a copy
Security             TLS, least-privilege identities, no secrets in code, access tests
Observability        Dashboards, searchable logs, traces, alerts routed to two people
Operations           Rollback rehearsed; runbooks cover DB, queue, email, and abuse
Cost                 Calculator estimate reviewed; budget alerts set
Privacy              Data map, retention/deletion flow, terms and privacy notice reviewed
```

## 8. Go-live plan

1. **Foundations:** Create separate production and staging projects, service identities, networking,
   secrets, logging, alerts, and infrastructure-as-code. Exit when a clean staging environment can
   be rebuilt from code.

2. **Staging:** Deploy the full stack and rehearse migrations, backup restore, DB failover, queue
   retries, upload limits, and rollback. Exit when every readiness gate has evidence.

3. **Private production:** Deploy production resources and run synthetic bookings and uploads.
   Keep member access closed. Exit when dashboards and end-to-end reminders are verified.

4. **Limited launch:** Onboard 2 or 3 gyms first. Keep the rest behind a feature flag. Watch booking
   success, latency, lock waits, connection use, task age, and email bounces for at least one busy
   booking window.

5. **General availability:** Add remaining gyms in batches. Pause expansion if the booking SLO is
   breached, error rate rises, or the queue age exceeds the reminder window.

6. **First weeks:** Review actual traffic against A1 and A2, tune limits, run another restore and
   failover drill, and update the runbooks.

**Cutover and rollback:** Import gym, class, and member reference data; compare row counts and
sampled records; verify uploaded objects and signed URLs. Point the app to production only after
synthetic checks pass. Keep the old laptop deployment available but read-only during the first
launch window. If booking errors exceed 1% for 5 minutes or p95 exceeds 500 ms for 10 minutes,
stop onboarding and route users back to the previous endpoint if data remains compatible. Never
switch writes to both systems. Reconcile bookings made during rollback before reopening.

## 9. Operations

```text
SLI / SLO   Booking success >= 99.9% monthly; booking p95 < 500 ms at A2
Watch       API errors/latency, DB CPU/connections/lock waits, queue age, email bounces,
            upload failures, per-gym booking volume, spend
Page        Booking errors > 1% for 5 min; DB unavailable; reminder queue age > 15 min
Ticket      Slow SLO burn, storage growth, repeated email bounces, budget threshold
On-call     Named primary and backup; freeze unrelated changes on launch day
Deploy      Canary revision; automatic rollback on booking SLI breach
Cost        Estimate with provider calculators; set budget alerts before limited launch
```

The 15-minute queue-age alert is an operational assumption; set it against the actual reminder
schedule and provider behavior. Do not retry email indefinitely: suppress invalid addresses and
honor provider bounce and complaint feedback.

## 10. Decisions

```text
D1  Hosting model
    Context   : A5 and a Node.js API with a 600 req/s assumed peak (A2)
    Options   : (a) managed containers  (b) Kubernetes  (c) self-managed VMs
    Chosen    : (a) Cloud Run
    Because   : the app is containerizable and A5 gives no platform team or custom
                networking requirement; its fit score is 41.5/50
    Gave up   : lower-level control over scheduling and network tuning
    Revisit if: measured steady load makes per-resource-second cost worse than
                committed capacity, or Cloud Run limits block the workload

D2  Booking database
    Context   : N3 and concurrent attempts on popular class capacity
    Options   : (a) PostgreSQL transaction  (b) separate booking service with its own store
    Chosen    : (a) Cloud SQL PostgreSQL HA
    Because   : one conditional update and booking insert need a shared transaction;
                A1 storage is about 4.7 GB/year with three copies
    Gave up   : application-level horizontal write scaling across regions
    Revisit if: lock waits stay above the latency target after query/index tuning

D3  Async reminder and confirmation delivery
    Context   : F3 must not slow booking and must survive provider outages
    Options   : (a) send inline  (b) outbox plus Cloud Tasks and worker
    Chosen    : (b)
    Because   : A1 implies about 60,000 bookings/week; asynchronous retries
                isolate email delays from the booking transaction
    Gave up   : exact send-time guarantees and immediate visibility of delivery
    Revisit if: workflows require replay, multiple independent consumers, or
                queue age routinely exceeds the reminder window
```
