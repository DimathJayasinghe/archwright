<!-- scenario: S-20 | agent: codex | variant: skill | run: 63
     date: 2026-12-26 | exit: 0 | seconds: 155 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 63, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 154.9, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:54:22Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions, transactional outbox,
idempotent consumers, least privilege, OpenTelemetry, and SLOs.

## 1. Production requirements

```text
F1  Members browse classes and book or cancel a spot.
F2  Gyms manage schedules, capacity, and class images.
F3  The app sends confirmations and time-sensitive reminders.
N1  A class must never be oversold, including during booking bursts.
N2  Retried requests and background jobs must not repeat booking effects.
A1  Launch traffic is 20,000 members across 30 gyms, with one launch region.
A2  Each member makes about 10 API requests/day; peak traffic is 10x average.
A3  Members make 2 bookings/week; busiest class: 1,000 attempts in 30 seconds.
A4  New image uploads average 20/day at 2 MB each.
A5  Start with 99.9% monthly API availability, RPO 5 minutes, RTO 1 hour.
```

The product requirements and customer geography are not in the prompt. A1 and A5 are planning
defaults; confirm them before committing to a region or service tier.

## 2. Napkin math

```text
API average = 20,000 x 10 / 86,400 = 2.3 requests/s
API peak    = 2.3 x 10 = 23 requests/s
Bookings    = 20,000 x 2 / 7 = 5,714/day, or 0.07/s average
Hot class   = 1,000 attempts / 30 s = 33 attempts/s on one class
Images      = 20/day x 2 MB x 365 = 14.6 GB/year before versions/replicas
Booking rows= 5,714/day x 500 B x 365 = about 1.0 GB/year raw
```

This fits one PostgreSQL primary without sharding. The hot class row is the first likely bottleneck,
so protect capacity in a transaction and load-test that burst. Image delivery and database connection
counts matter more than average API throughput.

## 3. Hosting model and service selection

Use one AWS region, with compute spread across availability zones. Run the Node API and a separate
worker as containers on ECS with Fargate. Keep the existing app a modular monolith; the worker is a
separate process from the same codebase. ECS/Fargate runs the containers without you managing hosts.
Use rolling deployments with health checks; configure at least two API tasks across zones. Verify
regional and tier-specific behavior against provider docs.

Scores use weights `fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1`. Scores are judgments for this
workload; costs and service limits need a pricing calculator and provider-doc check.

```text
Role: compute
Candidate             Fit Ops Rel Cost Lock Team Total
AWS ECS Fargate         5   4   4    3    4    3  40.5
VMs with Docker         4   2   3    4    5    2  32.5
Chosen: ECS Fargate. Stops fitting if steady compute cost exceeds a small
managed PaaS quote enough to justify a migration.

Role: relational database
Candidate                Fit Ops Rel Cost Lock Team Total
Amazon RDS PostgreSQL      5   4   4    3    4    2  39.5
PostgreSQL on VM           5   1   2    4    5    2  31.5
Chosen: RDS PostgreSQL. Stops fitting when tested primary capacity or storage
growth requires partitioning, a read replica, or a larger database tier.

Role: object storage
Candidate     Fit Ops Rel Cost Lock Team Total
Amazon S3       5   5   5    4    3    2  44.5
MinIO on VM     4   2   2    4    5    2  30.5
Chosen: S3. Stops fitting if required residency or contract terms cannot be
met in the selected region.

Role: background queue
Candidate                   Fit Ops Rel Cost Lock Team Total
Amazon SQS                    5   5   4    4    3    2  42.5
PostgreSQL outbox polling     4   4   3    5    5    4  40.0
Chosen: SQS. Stops fitting if delivery ordering becomes a hard requirement;
then assess FIFO queues and per-class ordering.

Role: email
Candidate     Fit Ops Rel Cost Lock Team Total
Amazon SES      4   4   4    5    3    2  39.0
Postmark        4   5   4    3    2    3  38.5
Chosen: SES. Stops fitting if delivery, support, or deliverability targets
are missed in a measured launch period.

Role: monitoring
Candidate                       Fit Ops Rel Cost Lock Team Total
CloudWatch + OpenTelemetry        5   4   4    3    3    2  39.0
Prometheus + Grafana self-run     4   2   3    4    5    2  32.5
Chosen: CloudWatch + OTel. Stops fitting if retention or tracing cost exceeds
the agreed budget; export telemetry through OpenTelemetry.
```

AWS is the default mapping, not a requirement. Comparable stacks are Google Cloud Run, Cloud SQL
for PostgreSQL, Cloud Storage, Cloud Tasks, and Cloud Monitoring; or Azure Container Apps, Azure
Database for PostgreSQL, Blob Storage, Service Bus, and Azure Monitor. Cloud Run is a managed
container platform and integrates with Cloud SQL and Cloud Tasks; confirm connection pooling and
regional availability for the chosen configuration. [Cloud Run docs](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run)

## 4. Production architecture

```text
Members / gym staff
        |
        | HTTPS
        v
Route 53 + TLS + WAF
        |
        v
Application Load Balancer
        |
        +----> ECS/Fargate API tasks in private subnets (2+ across zones)
        |             |
        |             +----> RDS PostgreSQL Multi-AZ
        |             +----> S3 via short-lived signed upload URLs
        |             +----> transactional outbox
        |
        +----> ECS/Fargate worker tasks
                      |
                      +----> SQS ----> SES
                      +----> RDS reminder state

CloudWatch + OpenTelemetry <---- API, worker, database, queue signals
Separate backup account <---- encrypted immutable database/object backups
```

RDS Multi-AZ provides a standby for failover; it is not a read scaling strategy by itself. [RDS
Multi-AZ documentation](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZ.html)
Send uploads directly to S3 with short-lived signed URLs, keep buckets private, and validate uploaded
content before making it available. [S3 signed URL docs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

## 5. Failure modes and edge cases

```text
Component          Copies / zones       SPOF?  Handling
API                2+ / 2+               no    Health checks; replace unhealthy tasks
PostgreSQL         primary + standby    no*   Multi-AZ failover; reconnect and retry
S3                 managed              no*   Versioning; restore drill
SQS                managed              no*   Retry, DLQ, idempotent worker
SES                one provider         yes   Queue retains work; reminders may be late
AWS region         one                  yes   Accept with A5; cross-region recovery later
On-call             primary + backup    no    Name both people and test escalation
```

`*` Provider-managed redundancy still needs a failover or restore drill. Availability and failover
times vary by service and configuration; verify against provider docs. A single region remains a
deliberate disaster-recovery risk under A5.

```text
Failure / edge case                         Handling
Database failover                           Drop connections, reconnect, retry with same key.
Two users take the last spot                Conditional capacity update in one DB transaction.
Same booking request arrives twice          Idempotency key plus unique booking constraint.
Outbox event is delivered twice             Consumer deduplication; SQS is at-least-once.
Class is cancelled after reminder queued    Worker rechecks current booking/class state.
Email service is slow or unavailable        Bounded retry, DLQ, alert on queue age; skip stale reminders.
Venue local time crosses daylight saving   Store UTC instant plus IANA venue timezone.
Upload has false extension or huge payload  Restrict size; inspect actual type/dimensions; strip metadata.
Staff user guesses another gym's ID         Enforce tenant authorization on every object access.
```

SQS standard queues may deliver duplicates or messages out of order, so consumers must be idempotent.
[Amazon SQS standard queue docs](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html)

## 6. Data protection

| Data | Backup and copies | Target RPO / RTO | Proof |
|---|---|---|---|
| Members, gyms, bookings | RDS automated backups/PITR plus encrypted immutable copy in separate account | 5 min / 1 h | Restore before launch; quarterly thereafter |
| Class images | S3 versioning plus replicated backup in separate account/region | 1 h / 4 h | Restore a sample before launch |
| App config and infrastructure | IaC and configuration in version control | 0 / 2 h | Rebuild staging from code |
| Secrets | Secrets Manager, restricted access, documented recovery | 0 / 1 h | Rotation and recovery drill |

Verify PITR retention, backup immutability, and cross-region options for the selected AWS configuration.
A restore must include database schema version and object files, not just database rows.

## 7. Readiness gates

Do not open general registration until each gate has evidence or a named owner accepts the risk.

| Gate | Evidence |
|---|---|
| Targets | Confirm A5, peak assumptions, region, and data retention policy |
| Load | Staging sustains 2x 33 booking attempts/s without overselling |
| Failure | Kill an API task; rehearse database failover and email outage |
| Data | Restore database and images; record elapsed recovery time |
| Security | TLS, secret manager, least-privilege roles, tenant isolation checks |
| Observability | Rate, errors, latency, saturation, DB health, queue age, email outcome |
| Operations | Named primary/backup on-call; tested rollback and runbooks |
| Cost | AWS pricing estimate and budget alert; verify all vendor prices and limits |
| Privacy | Map personal data, deletion path, retention, privacy notice, and gym access |

## 8. Go-live and cutover

1. **Foundation:** Set up separate production and staging accounts/projects, IaC, secrets, CI/CD,
   logging, and budget alerts. Exit when staging can be rebuilt from code.
2. **Staging:** Deploy the production topology at smaller size. Rehearse migrations, load, failover,
   restore, and rollback. Exit when all readiness gates pass.
3. **Private production:** Deploy production, verify health checks, backups, TLS, and synthetic
   bookings. Keep member registration closed.
4. **Limited launch:** Onboard a few gyms and a small member cohort. Watch booking success, errors,
   p95 latency, DB lock waits, queue age, and email delivery for at least one busy booking window.
5. **General availability:** Open the rest of the gyms and members once the limited launch meets
   targets. Freeze unrelated releases during launch.
6. **Rollback:** Disable new bookings or route traffic back to the prior app if booking errors or
   overselling appear. Keep the old system available until DNS TTLs expire. Never reverse a
   destructive schema change as the first rollback step; use expand-and-contract migrations.

## 9. Operations

Target `99.9%` monthly API availability, p95 under `500 ms` for normal API requests, and no
oversold classes. At 99.9%, the availability budget is about 43 minutes per 30-day month. Set alerts
on booking error rate, latency, DB connections/locks/storage, task restarts, queue age, and reminder
delivery failures. Route alerts to a named person and backup.

Keep API tasks stateless, cap database connections per task, and ensure the combined pool stays below
the database connection limit with admin/migration headroom. Use a connection pooler only if measured
connection pressure warrants it. Use expand-and-contract migrations and promote the same build
artifact from staging to production.

During the first month, compare real peak traffic and image growth with A2-A4, tune task/database
sizes, review alerts, and complete another restore and failover drill.

## 10. Decisions

```text
D1  Hosting model
    Context   : A1, A2; small launch team assumed, bursty web traffic
    Options   : (a) PaaS  (b) ECS/Fargate containers
    Chosen    : (b), AWS default pending provider preference
    Because   : A2 implies 23 API requests/s peak; containers provide stateless
                horizontal scaling without managing host VMs.
    Gave up   : More initial AWS networking and deployment setup than a PaaS.
    Revisit if: Team has no AWS operator or PaaS pricing/operations is materially better.

D2  Relational data
    Context   : N1, N2; booking capacity and membership are transactional
    Options   : (a) PostgreSQL on VM  (b) managed RDS PostgreSQL
    Chosen    : (b), Multi-AZ
    Because   : A3 has only 33 attempts/s on the hot class; a single relational
                primary can preserve the capacity invariant in a transaction.
    Gave up   : Managed-service premium and a provider-specific operational path.
    Revisit if: Load tests show primary limits or measured read demand dominates.

D3  Reminder delivery
    Context   : F3; email provider can be slow or unavailable
    Options   : (a) send in API request  (b) outbox, queue, worker, email provider
    Chosen    : (b), SQS + SES
    Because   : Failed email should not undo a committed booking; retries are
                isolated from the user request.
    Gave up   : Queue/worker operations and occasional duplicate email risk.
    Revisit if: Delivery targets fail or provider feedback indicates poor deliverability.
```

Open questions (defaults used above): Which region contains most members (choose the nearest
supported AWS region)? Is AWS already your team’s preferred cloud (otherwise choose the team’s
current cloud)? What monthly availability target and recovery budget do you need (defaults: 99.9%,
5-minute RPO, 1-hour RTO)?
