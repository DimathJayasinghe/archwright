<!-- scenario: S-20 | agent: codex | variant: skill | run: 84
     date: 2026-12-27 | exit: 0 | seconds: 135 | skill: 756f847
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 84, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 135.2, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:29:19Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: modular monolith, Twelve-Factor app, transactional outbox, idempotent jobs,
expand-and-contract migrations, and SLO-based operations.

Assumptions: one launch region; most users are in Sri Lanka or nearby; a small team runs the service.
Recommendation: Google Cloud in `asia-south1` (Mumbai), subject to latency and residency checks.
The forecast points to a managed container, managed PostgreSQL, object storage, and a small job queue.
It does not point to Kubernetes, microservices, or a cache yet.

## 1. Production requirements

- F1: Support 30 gyms and 20,000 members at launch, including class browsing, booking,
  cancellation, image uploads, and email reminders.
- N1: Target 99.9% monthly API availability; p95 under 300 ms for reads and 500 ms for booking
  requests, excluding email delivery. These are initial targets to validate with the team.
- N2: Database recovery target: RPO 5 minutes, RTO 1 hour. Image recovery target: RPO 1 hour,
  RTO 4 hours. These are planning targets, not provider guarantees.
- N3: Keep booking and capacity updates transactionally correct. A slow email provider must not
  block a booking.
- A1: Assume 8 API requests per member per day and a 3x peak-to-average factor. No usage or
  upload telemetry was provided.
- A2: Assume 4 bookings per member per month and about 1 KB per booking row before indexes.
- A3: Assume Sri Lanka and nearby countries are the primary audience. Confirm audience, residency,
  and legal requirements before selecting the final region.
- Non-goals: multi-region active-active, microservices, Kubernetes, and real-time class updates.

## 2. Napkin math

```text
API requests/day = 20,000 members x 8 = 160,000
Average API rate = 160,000 / 86,400 = 1.85 requests/s
Peak API rate = 1.85 x 3 = 5.6 requests/s

Bookings/month = 20,000 x 4 = 80,000
Bookings/year  = 80,000 x 12 = 960,000
3-year booking rows = 960,000 x 3 x 1 KB = about 2.9 GB raw
Allow about 6 GB for indexes and growth (planning estimate, load-test and measure).

Images: unknown. At 3,000 images x 1 MB each, initial image data is about 3 GB.
This example assumes 100 images per gym; actual upload volume and image sizes are unknown.
```

The average API load is modest. The risk to validate is synchronized booking activity when gyms
open popular classes. Load-test that path at twice the estimated peak and with many users competing
for the same final spots.

## 3. Hosting model and architecture

Use serverless containers for the stateless Node.js API and a separate worker service. Cloud Run
scales instances based on traffic and can scale to zero; set a minimum instance count if avoiding
cold starts matters, and cap maximum instances so database connections cannot grow without bound.
Cloud Run supports containerized services and configurable autoscaling. [Cloud Run overview](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run?gclsrc=aw.ds), [autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling?trk=article-ssr-frontend-pulse_little-text-block)

```text
Members / gym staff
        |
        | HTTPS
        v
Cloud DNS + HTTPS load balancer / Cloud Armor
        |
        | API requests
        v
Cloud Run: Node.js API ----------------------+
        |                                     |
        | SQL over private connection         | signed upload URL
        v                                     v
Cloud SQL for PostgreSQL                 Cloud Storage
  regional HA                            private bucket + CDN
        |
        | outbox rows
        v
Cloud Run worker <------ Cloud Tasks ------+
        |
        | email API
        v
Email provider
```

The production deployment should have separate staging and production projects, private database
connectivity, workload identities, managed secrets, and infrastructure defined in Terraform or
OpenTofu. Keep the database connection pool fixed per instance; choose the Cloud Run maximum
instances and pool size together.

Service options below use the standard weights: workload fit 3, operations 2, reliability 2,
cost 1.5, portability 0.5, team familiarity 1. Ratings are 1–5, based on the assumptions above.
They are directional because region, current team skills, and prices are not known.

```text
Role: compute; weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate          Fit Ops Rel Cost Lock Team  Total
Cloud Run            5   5   4    4    3    3   43.5 chosen
ECS on Fargate       5   4   4    3    4    3   40.5
Self-run VMs         4   2   3    4    5    3   33.5

Role: PostgreSQL; same weights
Candidate          Fit Ops Rel Cost Lock Team  Total
Cloud SQL           5   4   4    3    4    3   40.5 chosen
Self-run PostgreSQL 5   1   2    4    5    3   32.5

Role: object storage; same weights
Candidate          Fit Ops Rel Cost Lock Team  Total
Cloud Storage       5   5   4    4    4    3   44.0 chosen
Self-run MinIO      4   2   3    4    5    3   33.5

Role: async jobs; same weights
Candidate          Fit Ops Rel Cost Lock Team  Total
Cloud Tasks         5   4   4    4    3    3   41.5 chosen
Outbox + cron       4   4   3    5    5    4   40.0
```

Cloud SQL regional high availability uses primary and standby zones and synchronous replication;
Google documents failover downtime of about 60 seconds, which can vary. Existing connections drop,
so the app must reconnect and retry safely. [Cloud SQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability)

Cloud Tasks is a fit for reminder delivery because it supports asynchronous HTTP tasks with
controlled dispatch and retry behavior. Treat delivery as at-least-once: handlers must be
idempotent. [Cloud Tasks quickstart](https://docs.cloud.google.com/tasks/docs/add-task-queue)

Stops fitting: Cloud Run is still a fit unless the load test shows that sustained traffic or
instance scaling makes a provisioned container service cheaper or easier to control. Cloud SQL
needs resizing or read separation if measured database CPU, connections, or query latency exceed
the agreed SLO. Verify current regional availability, limits, SLAs, and prices with provider docs.

## 4. Deployment and service mapping

| Role | Recommended service | Notes |
|---|---|---|
| API and worker | Cloud Run | Separate services; same versioned container image |
| Relational data | Cloud SQL for PostgreSQL, regional HA | Private IP; PITR; fixed app connection pool |
| Uploads | Cloud Storage | Private bucket, versioning, signed upload and download URLs |
| Background work | Cloud Tasks | Reminder sends and retries; idempotency key per reminder |
| Email | Managed email provider | Configure SPF, DKIM, DMARC; process bounce and complaint events |
| Edge and protection | HTTPS load balancer, Cloud Armor, Cloud CDN | CDN for public class images; do not cache personal responses |
| Secrets and keys | Secret Manager, Cloud KMS | Workload identity; no service account keys in app config |
| Logs and metrics | Cloud Logging and Cloud Monitoring | Add OpenTelemetry traces for booking and reminder flows |
| Build and deploy | Cloud Build or GitHub Actions with federation | Promote the same image from staging to production |
| Infrastructure | Terraform or OpenTofu | Separate state per environment; review plans before apply |

Cloud Run integrates with Cloud SQL and Cloud Storage; database pooling is important when instances
scale out. [Cloud Run service integrations](https://docs.cloud.google.com/run/docs/integrate/using-gcp-services)

Equivalent starting points are AWS ECS/Fargate, RDS PostgreSQL, S3, and SQS; or Azure Container
Apps, Azure Database for PostgreSQL, Blob Storage, and Service Bus. The Google Cloud choice is a
starting recommendation, not a claim that it is universally better. Compare regional availability,
latency, support, team experience, and calculator estimates before committing.

Do not select a price from memory. Build a monthly estimate in the provider calculator using the
chosen region, always-on database HA, API and worker instance floors, image storage and egress,
load balancer, logs, backups, and email volume. Set budget alerts before production traffic.

## 5. Failure modes and edge cases

| Component or case | Failure or handling | Risk / evidence |
|---|---|---|
| API instance | Cloud Run replaces unhealthy instance | Kill-instance test in staging |
| Region | Single-region outage stops API and database | Accepted launch risk; restore to another region is slower |
| PostgreSQL | Regional HA failover; app reconnects and retries safely | Failover drill; verify RTO |
| Cloud Tasks | Delayed or duplicate task | Idempotent worker; alert on oldest task age |
| Email provider | Reminders delayed or rejected | Keep retrying within a cap; suppress hard bounces |
| Upload flow | Client uploads but API never marks complete | Pending state and cleanup job for orphan files |
| Booking race | Two members request the final seat | Atomic conditional update or row lock in one transaction |
| Reminder timing | Class changes, cancellation, or daylight-saving boundary | Recompute/cancel pending task; store UTC instant and venue time zone |
| Tenant access | Member guesses another gym's booking ID | Check tenant and object authorization on every request |
| Database connections | Scale-out exhausts database connections | Bound max instances and per-instance pool; alert on connection use |

The single-region deployment is an accepted single point of failure for a full regional outage.
Cloud SQL zone redundancy reduces zonal failure impact but does not provide regional disaster
recovery. Google describes cross-region recovery as a separate setup. [Cloud SQL disaster recovery](https://docs.cloud.google.com/sql/docs/postgres/intro-to-cloud-sql-disaster-recovery)

## 6. Data protection

| Data | Backup and copies | RPO | RTO | Proof |
|---|---|---:|---:|---|
| Members, gyms, bookings | Cloud SQL automated backups and PITR; encrypted copy in a separate project/account | 5 min | 1 h | Restore before launch, then quarterly |
| Class images | Cloud Storage versioning and cross-region or separate-account copy | 1 h | 4 h | Restore sample before launch |
| Infrastructure and config | Version-controlled IaC in remote repository | 0 | 2 h | Rebuild staging |
| Secrets and keys | Secret Manager and protected KMS key policy | 0 | 1 h | Rotation and access recovery drill |
| Queue and cache | Rebuilt from database/outbox; no cache planned initially | N/A | 1 h | Replay reminder job safely |

Keep an immutable backup copy in a separate account or project with separate credentials. Set
retention only after the business confirms privacy and deletion requirements. Cloud SQL’s documented
PITR and backup behavior must be checked against the selected edition and configuration.

## 7. Readiness gates

Launch only when each gate has evidence or an owner explicitly accepts the risk.

| Gate | Required evidence |
|---|---|
| Targets | Team agrees on SLO, RPO, RTO, peak assumption, and on-call owner |
| Load | Staging passes 2x expected peak, including contention for one class’s last spots |
| Failure | API instance kill, database failover, email outage, and task retry exercised |
| Data | Database and image restore completed and timed; migration rehearsed on a copy |
| Security | TLS, least privilege, upload validation, tenant authorization checks, no secrets in repo |
| Observability | Rate, errors, latency, saturation dashboards; alerts reach a named person |
| Operations | Booking, database failover, stuck reminders, and rollback runbooks reviewed |
| Cost | Region-based calculator estimate and budget alerts approved |
| Privacy | Data map, retention, deletion flow, privacy notice, and residency requirements reviewed |

## 8. Go-live and cutover

1. **Foundations:** create production and staging projects, network, IAM, secrets, IaC, and CI/CD.
   Exit when a clean pipeline can rebuild the stack. Roll back by removing the unused environment.
2. **Staging:** deploy the production topology at smaller size with synthetic data. Exercise every
   readiness gate. Roll back by redeploying the previous container image.
3. **Private production:** deploy the real stack, disable public signups, verify health checks,
   backups, email domain authentication, and synthetic bookings.
4. **Pilot:** onboard a few gyms first. Watch booking success, p95 latency, error rate, and reminder
   delivery for at least one full class-booking cycle.
5. **General availability:** open signup in batches and keep the previous image deployable.
   Pause onboarding if booking errors exceed the agreed SLO or database saturation is sustained.
6. **Data cutover:** if current laptop data matters, freeze writes, export PostgreSQL, restore to
   Cloud SQL, compare row counts and key booking totals, then switch the app. Keep the old system
   read-only until validation finishes. If data is disposable, seed production deliberately instead.
7. **Rollback:** before accepting production writes, switch traffic back to the old app if needed.
   After production writes begin, do not point the old app at stale data; pause bookings, export or
   reconcile new writes, then restore service on the production database.

Use expand-and-contract migrations so old and new app versions can overlap. Emails already sent
cannot be rolled back; gate bulk reminders until the booking state is verified.

## 9. Operations

Initial SLOs: 99.9% monthly API availability; p95 read latency below 300 ms; p95 booking latency
below 500 ms, excluding provider email latency. A 99.9% monthly target allows about 43 minutes of
downtime in a 30-day month. Treat these as starting targets and revise with real measurements.

Alert on API error budget burn, p95 latency, database CPU and connections, disk growth, failed
deploys, task age/retries, email bounces, upload failures, backup failures, and spend anomalies.
Assign a primary and backup on-call contact before the pilot; the current single developer is a
people-related single point of failure.

For the first month, review launch metrics daily, compare observed peak traffic and image egress
with A1/A3, tune instance and database limits, and run one restore and one failover drill. Keep
unrelated releases frozen during launch.

## 10. Decisions

```text
D1  Hosting model
    Context   : F1, N1; A1 estimates 5.6 peak API requests/s.
    Options   : (a) Cloud Run  (b) self-managed VMs
    Chosen    : (a)
    Because   : 5.6 peak requests/s does not justify a cluster or VM operations burden.
    Gave up   : Less control over runtime and scaling details.
    Revisit if: measured sustained load or cost makes provisioned containers preferable.

D2  Database
    Context   : N3; bookings need relational transactions and constraints.
    Options   : (a) Cloud SQL PostgreSQL  (b) self-run PostgreSQL
    Chosen    : (a), regional HA with PITR
    Because   : existing PostgreSQL skills and an estimated 6 GB planning footprint fit one primary.
    Gave up   : Managed HA costs more than a single self-run database.
    Revisit if: measured query load or connection demand exceeds the tested instance capacity.

D3  Reminder delivery
    Context   : N3; email provider delay must not block a booking.
    Options   : (a) Cloud Tasks plus worker  (b) synchronous email in API
    Chosen    : (a), with transactional outbox
    Because   : task retries isolate provider failure from the booking request.
    Gave up   : Reminders can be delayed and duplicate delivery needs idempotency.
    Revisit if: reminder volume or workflows need durable multi-step orchestration.

D4  Region and recovery
    Context   : A3; launch audience assumed to be Sri Lanka and nearby countries.
    Options   : (a) one region with restore plan  (b) active multi-region
    Chosen    : (a), start in asia-south1 after latency and residency checks.
    Because   : A1 is modest and no regional availability target was supplied.
    Gave up   : A regional outage can exceed the 1-hour RTO.
    Revisit if: a business requirement demands regional failover inside the RTO.
```

Before selecting a region, confirm the audience and legal/data-residency requirements. If you share
expected booking-release spikes, image volume, and an existing cloud preference, the sizing and
provider choice can be tightened.
