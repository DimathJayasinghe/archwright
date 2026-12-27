<!-- scenario: S-20 | agent: codex | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 104 | skill: 062b458
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 103.5, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:13:40Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: managed containers, PostgreSQL as the source of truth, tenant-scoped
authorization, transactional outbox for reminders, and gradual releases.

## 1. Production requirements

- F1: Serve 30 gyms and about 20,000 members; protect bookings from double
  booking when two people try for the last spot.
- N1: Start in one cloud region with availability zones. Target 99.9% monthly
  API availability; verify service SLAs and region support before choosing.
- N2: Target p95 API latency below 500 ms for ordinary requests. Measure booking
  requests separately and agree on their target before launch.
- A1: Assume 10 API requests per member per day, with a 10x peak around popular
  class openings. Replace this assumption with observed traffic when available.
- A2: Assume one small team without a dedicated platform engineer. Favor managed
  services and a modular monolith; avoid Kubernetes and microservices for launch.
- Non-goals: multi-region active-active, analytics warehouse, and real-time
  class updates.

## 2. Hosting and capacity estimate

A1 gives `20,000 members x 10 requests/day = 200,000 requests/day`.
That is `200,000 / 86,400 = 2.3 requests/second` on average. At a 10x
booking-opening peak, plan around `2.3 x 10 = 23 requests/second`; prove the
system at `23 x 2 = 46 requests/second` before launch.

That is a modest API rate. The harder launch risks are likely booking races,
database connection limits, a sudden booking spike, and email delivery—not
horizontal scale. The figures are assumptions, not a capacity guarantee.

Use a managed container platform for the Node.js API and a separate worker for
reminders. Container instances are disposable, so sessions, uploads, and job
state must live outside them. Set a maximum instance count and a bounded
PostgreSQL connection pool; autoscaling without a connection cap can overwhelm
the database.

## 3. Service selection

Provider fit is scored from 1 (poor) to 5 (excellent) for this workload.
Weights: workload fit 3, operations 2, reliability 2, cost 1.5,
portability 0.5, team familiarity 1. Familiarity scores are assumptions because
the team’s cloud experience is unknown. Costs and availability features need
provider calculator and regional verification.

```text
Role: managed container compute
Candidate                 Fit Ops Rel Cost Lock Team   Total
Google Cloud Run            5   5   4    4    4    3    44.0
Azure Container Apps        5   4   4    4    4    3    42.0
AWS ECS on Fargate          5   3   4    3    4    3    38.5

Cloud Run: 5x3 + 5x2 + 4x2 + 4x1.5 + 4x0.5 + 3x1 = 44.0
```

Cloud Run is the default recommendation if the team has no strong cloud
preference. It runs the API container and a separate reminder worker with less
infrastructure to operate than Kubernetes. It stops fitting if measured,
steady traffic makes per-resource pricing materially worse than reserved
capacity, or if required network or residency controls are unavailable in the
selected region. Cloud Run supports stateless services and jobs; instances have
disposable filesystems, so uploads must go to object storage. [Cloud Run
overview](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run)

```text
Role: managed PostgreSQL
Candidate                 Fit Ops Rel Cost Lock Team   Total
Google Cloud SQL             5   5   4    4    4    3    44.0
Azure PostgreSQL Flexible    5   4   4    4    4    3    42.0
AWS RDS for PostgreSQL       5   4   4    4    4    3    42.0

Cloud SQL: 5x3 + 5x2 + 4x2 + 4x1.5 + 4x0.5 + 3x1 = 44.0
```

Pick managed PostgreSQL with zone-redundant high availability where the
selected region and tier support it. PostgreSQL matches the relational booking
and capacity rules, while retaining standard PostgreSQL export paths. Use a
pooler or tightly bounded application pools. Azure documents zone-redundant
options and PgBouncer support; verify the exact tier and behavior in the
chosen region. [Azure Database for PostgreSQL overview](https://learn.microsoft.com/en-us/azure/postgresql/flexible-server/overview)

Recommended supporting roles: Cloud Storage for private image objects, Cloud
Tasks or Pub/Sub for reminder work, Secret Manager for credentials, and a
transactional email provider such as Amazon SES, Postmark, or SendGrid. Compare
their current region, deliverability, bounce handling, pricing, and data
processing terms before selection. Google documents Cloud Storage, Cloud Tasks,
Secret Manager, and Cloud SQL integrations for Cloud Run. [Cloud Run service
integrations](https://docs.cloud.google.com/run/docs/integrate/using-gcp-services)

## 4. Production architecture

```text
Members / gym staff
        |
        | HTTPS requests
        v
DNS + managed TLS + edge protection
        |
        | HTTPS
        v
Cloud Run API (stateless, autoscaled, max instances set)
    |             |                 |
    | SQL         | signed upload   | outbox event
    v             v                 v
Cloud SQL     Cloud Storage     Cloud Tasks
PostgreSQL    private objects       |
    ^                               | authenticated task
    | SQL                           v
    +------------------------ Cloud Run worker
                                    |
                                    | HTTPS email API
                                    v
                              Email provider
```

Keep the database and application in one region, with application instances
spread across zones as supported by the platform. The database is private;
only the API and worker service identities may connect. Clients upload directly
to object storage with short-lived signed URLs. The API stores object metadata
and ownership in PostgreSQL.

If choosing AWS instead, the equivalent starting point is ECS/Fargate, RDS for
PostgreSQL, S3, SQS, Secrets Manager, and SES. Azure’s corresponding options
include Container Apps, Azure Database for PostgreSQL Flexible Server, Blob
Storage, Service Bus, Key Vault, and an external email provider. Confirm
current product names, region availability, and pricing before committing.

## 5. Failure modes and edge cases

```text
Component       Copies / zones     Failure effect                 Mitigation
API             multiple / zones   Requests fail on instance      Health checks;
                                                                  gradual rollout
PostgreSQL      primary + standby  Booking writes pause on failover HA; reconnect;
                                                                  retry safely
Object storage  managed service    Upload or image reads fail     Retry; retain
                                                                  metadata and keys
Task queue      managed service    Reminders delayed              Retry; alert on age
Email provider  one provider       Reminders delayed or bounced   Queue; suppress
                                                                  bad addresses
Region          one region         Whole app unavailable           Accept at 99.9%;
                                                                  restore elsewhere
On-call         small team         Slow incident response           Name a backup;
                                                                  keep runbooks
```

Assume one region at launch: a region outage remains a single point of failure.
That is the cost of keeping the first deployment and recovery plan simpler.
Database failover and restore drills are readiness gates; otherwise the standby
and backups are unproven.

```text
#  Edge case                              Handling
E1 Two members request the last place     Reserve capacity in a transaction
                                          with a conditional update or row lock
E2 Client retries after a timeout         Accept an idempotency key for booking
E3 Reminder job is delivered twice       Unique reminder key; worker is idempotent
E4 Class changes time or is cancelled     Recheck current class state before send
E5 Venue crosses a daylight-saving shift Store UTC instant and venue time zone
E6 Image has a false extension or huge    Check real type, dimensions, and size;
                                          strip location metadata
E7 One gym accesses another gym’s data   Enforce tenant scope server-side;
                                          test cross-tenant denial
```

## 6. Data protection

Set these targets as initial assumptions and verify that the selected service
configuration can meet them. Store database backups and object versions in a
separate account or project with a protected, immutable copy.

```text
Data              Backup / copies                 RPO      RTO    Test
Bookings, members Managed backups + point-in-time  5 min    1 h    Restore drill
                  recovery; immutable copy
Images            Object versioning + separate     1 h      4 h    Sample restore
                  account copy
Config and code   Version control + infrastructure 0         2 h    Rebuild staging
                  as code
Secrets           Managed secret store; protected  0         1 h    Rotation drill
                  recovery access
```

Include database schema version and required secrets in the restore procedure.
Do not put uploads on container disks. Define retention and deletion handling
for member records, logs, backups, and image objects.

## 7. Readiness gates

Do not open bookings until each gate has evidence or a named owner accepts the
remaining risk.

```text
Gate             Evidence required
Targets          Peak assumption, SLO, RPO, and RTO agreed
Load             Staging passes 46 requests/second; bottleneck identified
Concurrency      Parallel last-seat booking attempts never oversell
Failure          Instance kill and database failover rehearsed
Data             Database and image restore completed and timed
Security         TLS, least-privilege identities, secret storage, tenant checks
Uploads          Type, size, dimensions, and authorization checks enforced
Email            Bounce and complaint handling; duplicate reminders tested
Operations       Dashboards, alerts, runbooks, named primary and backup on-call
Cost             Provider calculator estimate and budget alerts reviewed
Privacy          Retention, deletion, privacy notice, and data map reviewed
```

## 8. Go-live and cutover

1. **Foundations:** Create separate staging and production projects, networking,
   service identities, secret storage, infrastructure as code, and deployment
   pipeline. Exit when a clean environment can be rebuilt from code.
2. **Staging:** Deploy the same container image intended for production. Run
   migrations, load and failure checks, booking race checks, email sandbox
   checks, and a timed restore. Roll back by redeploying the previous image;
   database changes must remain backward compatible.
3. **Private production:** Deploy production services, block public booking
   access, verify TLS, monitoring, database backups, object permissions, and
   synthetic booking flows.
4. **Limited launch:** Invite a few gyms first. Watch booking errors, latency,
   database connections, queue age, email bounces, and support reports. Pause
   sign-ups or disable new bookings if the error-rate or correctness threshold
   agreed in the runbook is crossed.
5. **General availability:** Open all gyms after the limited period meets SLOs
   and no unresolved booking integrity issue remains. Keep rollback to the
   previous API image ready.
6. **Cutover from laptop:** Treat the laptop as a development environment, not
   production. Create production schema via versioned migrations and load only
   approved gym/member data. If existing live data must move, rehearse a
   database export/import, freeze writes, compare row counts and samples, then
   switch DNS. Keep the old system available for the agreed rollback window.
   Email already sent and destructive schema changes cannot be recalled.

## 9. Operations

Start with a 99.9% monthly API availability target, p95 latency under 500 ms
for ordinary requests, and a reminder queue-age alert tied to the reminder
lead time. These are proposed targets, not achieved results. Track request
rate, errors, duration, CPU/memory, database connections and slow queries,
booking outcomes, queue age, email delivery/bounce rates, and spend.

Route paging alerts to a named person and backup. Alert on user-visible failure
rates, sustained latency, database saturation, failed backups, and reminders
nearing their send deadline. In the first month, compare actual traffic with A1,
tune instance and connection caps, perform a restore drill, and review alert
quality. Verify all pricing, service limits, and SLAs with provider documentation
and calculators.

## 10. Decisions

```text
D1  Hosting model
    Context   : A2, N1, N2
    Options   : (a) managed containers  (b) Kubernetes or self-managed VMs
    Chosen    : (a) Cloud Run as the default candidate
    Because   : A2 favors a small operational surface; A1 peaks at about 23 RPS
    Gave up   : Node and networking control available on VMs or Kubernetes
    Revisit if: region, networking, or measured steady cost fails the requirements

D2  Database
    Context   : F1, E1, N1
    Options   : (a) managed PostgreSQL  (b) PostgreSQL on a VM
    Chosen    : (a) managed PostgreSQL with zone redundancy if available
    Because   : F1 needs transactions; A1’s 23 RPS peak is modest
    Gave up   : Lower raw hosting cost and full OS control from self-running it
    Revisit if: tested database throughput or connection limits miss the peak target

D3  Reminder delivery
    Context   : N2 and email reminders; duplicates and provider outages are possible
    Options   : (a) synchronous email send  (b) outbox plus managed task queue
    Chosen    : (b) transactional outbox plus queue and idempotent worker
    Because   : E3 and provider delays must not block a booking response
    Gave up   : Extra queue configuration, worker deployment, and delivery monitoring
    Revisit if: reminder volume and delay targets justify a dedicated notification service
```

The provider mappings and service descriptions were checked against public
documentation on 2026-12-27. Scores are workload judgments, not vendor guarantees.
Cloud Run and PostgreSQL are a starting recommendation; confirm the team’s cloud
experience, required region, privacy obligations, and budget before final selection.
