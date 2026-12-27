<!-- scenario: S-20 | agent: codex | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 88 | skill: 062b458
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 88.1, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:16:38Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions for capacity,
transactional outbox, idempotent consumers, least privilege, SLOs and error budgets.

## 1. Production requirements

```text
F1  Members browse classes and book or cancel a spot at one of 30 gyms.
F2  Staff manage classes, capacity, members, and uploaded images.
F3  Confirmation and reminder emails arrive reliably; late reminders are skipped.
N1  Never sell more spots than a class can hold, including at booking opening.
N2  A retried request or job must not create a duplicate booking or email.
N3  Book p95 < 500 ms during the launch spike; API availability target 99.9% monthly.
A1  20,000 members, 30 gyms; assume 3 bookings/member/week.
A2  Peak assumption: 1,000 booking attempts over 10 seconds (100 requests/s).
A3  Images average 1 MB; set a 10 MB upload limit pending product confirmation.
```

## 2. Napkin math

```text
Bookings/day = 20,000 x 3 / 7             = about 8,600/day
Average rate = 8,600 / 86,400             = about 0.10 bookings/s
Peak rate    = 1,000 / 10                 = 100 requests/s (A2)
              -> brief contention on a few class rows is the main scaling risk
Booking data = 8,600 x 365 x 0.5 KB       = about 1.6 GB/year before indexes,
                                                audit fields, and replicas
Images       = 20,000 members x 2 x 1 MB  = about 40 GB initial (assumption)
              -> object storage, direct upload, and CDN; never store image bytes in Postgres
```

The peak estimate is an assumption, not a forecast. Revisit it when you know how many members
receive a class-opening notification at once. Load-test at twice the expected peak.

## 3. Hosting model and architecture

Use AWS in one region across at least two availability zones. Run the Node.js API as containers
on ECS Fargate behind an Application Load Balancer. ECS replaces unhealthy tasks and scales task
count using CPU and request metrics. Keep at least two tasks running; cap autoscaling and database
connections so a traffic spike cannot exhaust PostgreSQL. Deploy a new task revision gradually,
then roll back to the last image if health checks or booking SLIs worsen.

```text
 Members / gym staff
          │ HTTPS
          ▼
  DNS + WAF + load balancer
          │
          ▼
  Node.js API tasks (private subnets, 2+ AZs)
      │              │                 │
      │ booking      │ image upload    │ outbox relay
      ▼              ▼                 ▼
  RDS PostgreSQL   S3 private bucket   SQS queue
  Multi-AZ          presigned URL        │
      │                                 ▼
      └── outbox                    email worker
                                        │
                                        ▼
                                  email provider
```

Keep the app a modular monolith for now. Use modules for bookings, gyms, members, media, and
notifications. The API, outbox relay, and email worker can use the same code image with separate
process commands and resource limits.

## 4. Service selection

Scores are 1–5; weights are fit 3, operations 2, reliability 2, cost 1.5,
portability 0.5, team familiarity 1. Totals are out of 50. Scores assume a small team,
one-region launch, and no existing cloud commitment. Verify regional availability, quotas,
pricing, and published SLAs against provider docs before provisioning.

```text
Role: compute
Candidate                 Fit Ops Rel Cost Lock Team Total
ECS Fargate + ALB           5   4   4    3    3    3  39.0
Cloud Run                   4   5   4    4    3    2  39.0
Chosen: ECS Fargate + ALB; tie-breaker is one-provider integration with the
database, queue, object store, and email. Stops fitting if the team has no one
who can operate AWS; then prefer a managed PaaS the team already knows.

Role: relational database
Candidate                 Fit Ops Rel Cost Lock Team Total
RDS PostgreSQL Multi-AZ     5   4   4    3    4    3  40.0
Managed Supabase Postgres   4   5   3    4    3    2  37.5
Chosen: RDS PostgreSQL. Stops fitting if tested peak traffic cannot meet the
booking latency target within the team's connection cap and affordable instance size.

Role: object storage
Candidate                 Fit Ops Rel Cost Lock Team Total
Amazon S3                   5   5   5    4    4    3  46.5
Cloudflare R2               4   5   4    4    3    2  39.0
Chosen: S3 for presigned uploads, lifecycle rules, and same-cloud access.
Stops fitting if egress or storage cost exceeds the agreed media budget.

Role: queue
Candidate                 Fit Ops Rel Cost Lock Team Total
Amazon SQS                  5   5   4    5    3    3  44.0
Self-run RabbitMQ           4   2   3    4    5    2  32.0
Chosen: SQS for retryable background work. Stops fitting if ordered, high-volume
stream processing becomes a product requirement.

Role: email
Candidate                 Fit Ops Rel Cost Lock Team Total
Amazon SES                  4   4   4    5    3    3  40.0
SendGrid                    4   4   4    3    3    3  37.0
Chosen: SES to keep delivery in the AWS account. Stops fitting if deliverability,
template tooling, or support needs exceed the team's ability to operate it.
```

## 5. Production architecture details

Use managed RDS PostgreSQL with Multi-AZ failover, automated backups, and point-in-time recovery.
PostgreSQL is a good fit because bookings need transactions and staff need relational queries.
Avoid Redis at launch: class schedules and member views can start with indexed SQL queries.
Add a cache only after measurements show a read bottleneck.

Store image metadata and ownership in PostgreSQL; store image bytes in a private S3 bucket.
The API issues short-lived presigned upload URLs. Validate type and size, scan or re-encode images,
and serve approved images through a CDN. Clean up incomplete uploads.

Use SQS for notification work. In the same transaction as a booking change, write an outbox row.
A relay publishes it to SQS; consumers deduplicate by event ID. This avoids the failure case where
the booking commits but its confirmation event is lost. Email provider failure delays messages;
it must not undo a booking.

## 6. Failure modes and edge cases

```text
Component          Copies/Zones      Effect if unavailable        Handling
API tasks           2+, 2+ AZs         Requests fail or slow        Health checks, autoscale
PostgreSQL          Multi-AZ           Booking writes pause         Reconnect, bounded retry
SQS                 Managed            Emails are delayed           Retry, DLQ, age alert
Email provider      One provider       Messages are delayed         Queue and retry; accept risk
AWS region          One region         App is unavailable            Restore in another region
DNS / deploy access Managed / team     Cutover or deploy blocked     Runbook, second operator
```

```text
#  Edge case                            Handling
E1 Two people take the last spot        Conditional capacity update in one DB transaction
E2 Client retries after timeout         Idempotency key; unique booking constraint
E3 Reminder races with cancellation     Recheck booking state immediately before sending
E4 Worker sends twice after retry       Unique event ID; record send state and dedupe
E5 Class time crosses DST or zones      Store UTC instant and venue IANA time zone
E6 Image upload is partial or invalid   Size/type checks, quarantine, orphan cleanup
E7 Database connections spike on scale  Per-task pool cap; total cap below DB connection limit
```

## 7. Data protection

```text
Data             Backup / copies                    RPO       RTO     Proof
Bookings/users   PITR + daily encrypted export;     <= 5 min  <= 2 h  Restore drill
                 copy in separate account
Images           S3 versioning + lifecycle;         <= 1 day  <= 4 h  Sample restore
                 replicated backup in vault
App/config       Git + infrastructure as code;      0         <= 2 h  Rebuild staging
                 protected remote
```

These are proposed targets; confirm them with the business. Keep an immutable backup copy in a
separate account. Run and time a full database restore before launch. A backup that has not been
restored is not proven.

## 8. Security and abuse

Use TLS, encrypted storage, managed secrets, and workload roles with least privilege. Check gym
and member authorization on every object access. Rate-limit sign-in and booking attempts, validate
uploads, block public bucket access, and avoid logging tokens or sensitive member data. Confirm
privacy, retention, deletion, and payment obligations for the launch markets.

## 9. Readiness gates and go-live

Do not open general access until each gate has evidence or a named owner accepts the risk.

```text
Gate                 Evidence required
Targets              SLO, peak assumption, RPO/RTO, monthly cloud budget owner
Load                 2x 100 requests/s booking test; no oversell; p95 under 500 ms
Failure              Kill API task; exercise DB failover; stop email provider in staging
Data                 Backup enabled; restore completed and timed; migrations rehearsed
Security             Authorization checks, TLS, secret scan, upload limits, dependency review
Operations           Dashboards, alerts routed to on-call, runbooks, rollback practiced
Cost                 Calculator estimate and budget alerts; verify provider prices and limits
Product/legal        Support process, privacy notice, retention and deletion path agreed
```

Launch in phases:

1. **Foundation:** create separate production and staging accounts, network, roles, secrets,
   infrastructure-as-code, CI/CD, logs, alerts, and budget alarms. Rollback: remove the new stack.
2. **Staging:** deploy the production topology at smaller size, use synthetic data, test migrations,
   booking contention, email retries, and restore. Exit when all gates pass.
3. **Private production:** deploy with real DNS and certificates, but allow staff and synthetic
   traffic only. Verify dashboards, emails, backups, and support access.
4. **Limited launch:** onboard a few gyms first. Hold for at least one full booking/reminder cycle.
   Roll back by disabling new signups and routing API traffic to the previous release; preserve
   committed bookings and use forward fixes for schema changes.
5. **General availability:** onboard the remaining gyms in batches. Keep capacity headroom and
   staffed incident coverage. Pause onboarding if error rate, latency, or queue age breaches target.

If there is existing laptop data, export it, restore into production, compare row counts and key
checksums, then freeze writes and switch DNS. Keep the old system read-only until the DNS TTL has
expired and the new system is verified. If no real data exists, seed only required gym and class
reference data. Do not dual-write bookings.

## 10. Operations and decisions

Track request rate, errors, latency, and saturation, plus booking conflicts, database connections,
queue age, email bounces, upload failures, and cost. Initial targets: 99.9% monthly API success;
booking p95 under 500 ms at 2x expected peak; reminder queue age under 5 minutes during normal
operation. Page on sustained user-visible SLO breach or a growing queue that threatens reminders.
Assign a primary and backup on-call person; a single developer is a production single point of
failure.

```text
D1  Hosting model
    Context   : Node API, small team, 30 gyms and 20,000 members
    Options   : (a) managed containers  (b) managed Kubernetes  (c) one laptop or VM
    Chosen    : ECS Fargate + ALB in two or more availability zones
    Because   : removes host patching and supports gradual task replacement and scaling
    Gave up   : more platform configuration than a single-app PaaS
    Revisit if: no AWS-capable on-call exists or operations time becomes disproportionate

D2  PostgreSQL
    Context   : class capacity and booking history must remain consistent
    Options   : (a) managed PostgreSQL  (b) self-run PostgreSQL  (c) NoSQL store
    Chosen    : RDS PostgreSQL Multi-AZ with bounded application pools
    Because   : transactions and conditional updates prevent oversells; managed failover
    Gave up   : higher cost than a laptop or self-run single VM
    Revisit if: measured load cannot meet the target with the connection cap and tuned indexes
```

At 10x membership, first revisit database connection count, schedule query indexes, and hot class
rows. Do not shard preemptively. Add a read replica or schedule projection only if measured reads
justify it; a single class’s last spot still needs one authoritative transactional update.

The main uncertainty is the actual class-opening spike and the team’s AWS experience. The first
load test and a named backup on-call will resolve the most important launch risks.
