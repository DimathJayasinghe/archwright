<!-- scenario: S-20 | agent: codex | variant: skill | run: 73
     date: 2026-12-26 | exit: 0 | seconds: 150 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 73, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 150.0, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T18:02:29Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions for
booking capacity, idempotent jobs, OpenTelemetry, and SLOs.

Summary
- Start with one regional deployment of the Node.js API, managed PostgreSQL,
  object storage, and a managed task queue.
- Default recommendation: Google Cloud Run, Cloud SQL for PostgreSQL,
  Cloud Storage, and Cloud Tasks, with a transactional email provider.
- Launch to a few gyms first. Prove booking correctness, restore, failover,
  and rollback before opening access to all 30 gyms.

## 1. Production requirements

```text
F1  Booking: a class cannot be overbooked, including simultaneous requests.
F2  Reminders: send email for upcoming bookings; cancellation or reschedule
    must prevent a stale reminder where practical.
N1  Availability: target 99.9% monthly for booking API (about 43 min budget).
N2  Recovery: database RPO <= 5 min and RTO <= 1 hour; verify in restore drills.
N3  Security: tenant isolation across 30 gyms; private uploads; TLS; audited access.
A1  Load: 20,000 members, each making 2 bookings/week; peak booking traffic is
    20x average during popular class openings.
A2  Team: small team without a dedicated platform engineer; cloud provider not set.
A3  Data: one region is acceptable; no stated residency or compliance requirement.
```

Non-goals: multi-region active-active, microservices, Kubernetes, and real-time
analytics. Confirm data residency, privacy obligations, budget, and on-call
coverage before choosing the production region and final service tier.

## 2. Napkin math

```text
Bookings: 20,000 members x 2/week = 40,000/week
          40,000 / 7 = 5,714/day; 5,714 / 86,400 = 0.066/s average
          0.066 x 20 = 1.32 bookings/s peak (A1)
          -> ordinary API capacity is modest; protect the last class seat
             with a database transaction and load-test the booking burst.

API reads: assume 10 reads/member/day (A1 extension)
           20,000 x 10 / 86,400 = 2.3 reads/s average
           2.3 x 20 = 46 reads/s peak
           -> managed containers and one PostgreSQL primary are a reasonable start.

Reminder jobs: 5,714 bookings/day; assume one reminder per booking
               5,714 / 86,400 = 0.066 jobs/s average
               -> a managed queue absorbs spikes and retries without making
                  booking requests wait for email.

Storage: assume 20,000 members x 2 MB profile images = 40 GB initial (A4)
         -> use object storage; actual image sizes and retention determine growth.
```

A4: image estimate is a planning placeholder; measure current upload sizes and
retention before setting storage budgets. The traffic factors are assumptions,
not observed measurements.

## 3. Hosting model and production architecture

Use serverless containers for the API. The platform starts container instances
from the deployed image and scales them with request load; set a nonzero minimum
instance count if cold-start latency is unacceptable. Bound maximum instances
and database connections together so a traffic spike cannot exhaust PostgreSQL.
Cloud Run supports instance scaling and gradual revision traffic changes;
verify current regional availability and limits before provisioning. [Cloud Run autoscaling](https://docs.cloud.google.com/run/docs/about-instance-autoscaling),
[Cloud Run rollouts](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)

```text
                         ┌───────────────────────┐
                         │ Browser / mobile app  │
                         └───────────┬───────────┘
                                     │ 1 HTTPS sync
                                     ▼
┌─────────────────────────────────────────────────────────────┐
│ Public edge / HTTPS load balancing                          │
└──────────────────────────────┬──────────────────────────────┘
                               │ 2 HTTPS sync
                               ▼
                  ┌─────────────────────────────┐
                  │ Node.js API, Cloud Run      │
                  │ stateless, bounded instances│
                  └───────┬────────┬────────────┘
                          │        │
       3 SQL sync          │        │ 4 signed upload URL
                          ▼        ▼
              ┌────────────────┐  ┌────────────────┐
              │ Cloud SQL      │  │ Cloud Storage  │
              │ PostgreSQL HA  │  │ private bucket │
              └──────┬─────────┘  └────────────────┘
                     │ 5 enqueue after commit
                     ▼
              ┌────────────────┐   6 HTTPS async   ┌──────────────┐
              │ Cloud Tasks    │──────────────────▶│ Email API    │
              │ retry queue    │                   └──────────────┘
              └────────────────┘

1 booking and class reads; 2 API request; 3 booking transaction;
4 direct image upload; 5 reminder task; 6 send reminder.
```

Cloud SQL regional high availability keeps a standby in another zone; Google
documents failover downtime as environment-dependent, so the application must
reconnect and retry safely. [Cloud SQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability)
Cloud Tasks supports configured retry limits and intervals; make the reminder
handler idempotent because a task can be retried. [Cloud Tasks retries](https://docs.cloud.google.com/tasks/docs/configure-retry-task)

## 4. Service selection

Weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1. Scores are
system-specific planning judgments; confirm region, service tier, limits, and
price with provider documentation and calculators.

```text
Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate               Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Run                 5    5    4    4    3    4    44.5  strong fit
Managed PaaS (Render)     4    5    3    4    4    5    41.0  strong fit
AWS ECS Fargate           5    3    5    3    4    3    40.5  strong fit
Top: Cloud Run = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 4x1 = 44.5
Stops fitting when: private networking or steady-load pricing tests favor a
                   different container host.
```

```text
Role: relational database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                        Fit  Ops  Rel Cost Lock Team   Total  Rating
Amazon RDS PostgreSQL Multi-AZ     5    4    5    3    4    3    42.5  strong fit
Cloud SQL PostgreSQL HA            5    4    4    3    4    4    41.5  strong fit
Self-run PostgreSQL VM             5    1    2    5    5    2    33.0  acceptable
Top: Amazon RDS PostgreSQL Multi-AZ = 5x3 + 4x2 + 5x2 + 3x1.5 + 4x0.5 + 3x1 = 42.5
Stops fitting when: the load test shows one primary cannot meet booking latency
                   or connection capacity.
```

Cloud SQL is one point behind RDS in this scoring; choose it to keep the default
deployment on one cloud and because the assumed team familiarity is higher.
Re-score if the team already operates AWS.

```text
Role: object storage   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate              Fit  Ops  Rel Cost Lock Team   Total  Rating
Google Cloud Storage     5    5    5    4    3    4    46.5  strong fit
Amazon S3                5    5    5    4    4    3    46.0  strong fit
Local disk               2    2    1    5    5    4    26.0  poor fit
Top: Google Cloud Storage = 5x3 + 5x2 + 5x2 + 4x1.5 + 3x0.5 + 4x1 = 46.5
Stops fitting when: residency, access patterns, or measured egress costs favor
                   another bucket or region.
```

```text
Role: queue and reminders   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Tasks + email API       5    5    4    4    3    5    46.5  strong fit
SQS + SES                     4    4    5    4    4    3    41.0  strong fit
Postgres job table + SMTP     3    3    3    5    5    4    35.0  acceptable
Top: Cloud Tasks + email API = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 5x1 = 46.5
Stops fitting when: task backlog age exceeds the reminder window or provider
                   delivery and bounce handling fail product needs.
```

Compact cloud mapping if you prefer another provider: AWS ECS/Fargate, RDS
PostgreSQL Multi-AZ, S3, SQS, SES; Azure Container Apps, Azure Database for
PostgreSQL, Blob Storage, Service Bus, and an email provider. Verify service
availability, names, pricing, and features in the target region.

## 5. Failure and edge cases

Single point of failure pass:

```text
Component       Copies  Zones  Failover            Tested       SPOF?  Fix or risk
DNS / edge      managed regional provider          provider     no     verify tier
API             >=2     >=2   health routing       kill test    no     bounded scale
PostgreSQL      1+1     2     standby promotion    failover     no     reconnect
Cloud Tasks     managed regional provider          outage test  no     retries
Email provider  1       -     none                 outage test  yes    delayed mail
Region          1       -     restore elsewhere    restore      yes    accepted at N1
On-call         >=2     -     escalation           rehearsal    yes    name backup
```

```text
# Component       Failure              Effect                Detect          Mitigate
1 API             bad deploy            booking errors         5xx / latency   canary, rollback
2 PostgreSQL      failover or overload  writes pause           DB alerts       reconnect, pool cap
3 Cloud Tasks     backlog or retry      reminders late         queue age       retry, alert, replay
4 Email provider  down or throttled     reminders delayed      send failures   queue and retry
5 Storage         upload failure        image missing          upload errors   retry upload, cleanup
6 Identity / auth token or role issue   access denied/leak     auth audit      revoke, least privilege
```

Residual risk: a regional outage takes the app offline; cross-region recovery is
a later investment if the business requires a tighter regional-outage RTO.

```text
# Edge case                            Handling
E1 Two members take the last spot      In one transaction, lock the class row
                                       or use conditional capacity update.
E2 Booking retry after timeout         Require idempotency key; unique booking
                                       constraint per member and class.
E3 Reminder after cancellation         Recheck booking state at send time;
                                       dedupe by booking and reminder type.
E4 Daylight-saving class time          Store UTC instant plus gym IANA time zone;
                                       define behavior for ambiguous local times.
E5 Cross-gym ID guessing               Scope every query and authorization check
                                       by gym_id; test tenant isolation.
E6 Upload is wrong type or oversized   Enforce size and content checks; private
                                       bucket; expire incomplete uploads.
E7 Queue or email duplicate delivery   Idempotent handler; provider message ID;
                                       track delivery and suppression state.
```

## 6. Data protection

```text
Data class       Store           Backup / copies                       RPO    RTO   Tested
Bookings, users  Cloud SQL HA    PITR + export to locked separate       5 min  1 h   gate
                                 project; primary and standby zones
Images           Cloud Storage   versioning + separate-project copy     1 h    4 h   gate
Config / code    source control  remote repo + infrastructure as code    0      2 h   gate
Secrets          secret manager  protected recovery access; documented  0      1 h   gate
```

Cloud SQL supports point-in-time recovery, which restores to a new instance;
test the full restore and application reconnection path. [Cloud SQL PITR](https://docs.cloud.google.com/sql/docs/postgres/backup-recovery/pitr?hl=en)
Cloud Storage signed URLs provide time-limited access for direct uploads; treat
the URL as a bearer credential and keep its lifetime short. [Cloud Storage signed URLs](https://docs.cloud.google.com/storage/docs/access-control/signed-urls?hl=en)

## 7. Readiness gates

```text
Gate                 Evidence required
Targets              Owners approve SLO, RPO/RTO, region, budget, on-call pair.
Load                 Load test at 2x the assumed 46 reads/s and 1.32 bookings/s
                     peak; verify booking p95 and database connections.
Failure              Kill API instances; simulate DB failover and email outage.
Data safe            Restore DB and sample images; time and record recovery.
Secure               No repo secrets; least privilege; tenant isolation checks;
                     upload type and size restrictions.
Observable           Dashboards for errors, latency, saturation, DB and queue age;
                     alerts reach a named person.
Operable             Rollback and runbooks rehearsed; backup on-call identified.
Cost bounded         Calculator estimate and budget alerts; verify all limits.
Legal / privacy      Data map, retention, deletion, user notice, and residency
                     reviewed for the launch countries.
```

## 8. Go-live and cutover

1. **Foundation:** create separate production and staging projects, deploy
   infrastructure from code, configure secrets, alerting, and backups.
   Exit: a fresh environment can be built from the repository.
2. **Staging:** deploy the same image intended for production; run migrations,
   booking contention, reminder retry, restore, and failover drills.
   Exit: all readiness gates pass.
3. **Private production:** deploy with no public launch; verify health checks,
   synthetic booking, image upload, and email delivery.
   Exit: production data paths and dashboards are confirmed.
4. **Pilot:** onboard 2–3 gyms for one week. Set a named incident lead and
   freeze unrelated releases. Roll back API traffic if booking errors or latency
   exceed the agreed SLO; keep additive schema changes backward-compatible.
5. **General availability:** enable remaining gyms in batches. Watch booking
   success, class capacity conflicts, queue age, database connections, and
   email bounces after each batch.
6. **First month:** compare real traffic and image growth to assumptions, tune
   limits, rehearse restore, and update runbooks.

For a new deployment, migrate only required gym/member/class data. Reconcile row
counts and sample bookings before enabling writes. If replacing a live database,
freeze writes, take and verify a final backup, migrate, compare counts, then
switch traffic. Keep the old app available for read-only inspection until the
rollback window ends. Do not reverse a destructive schema migration as part of
an API rollback.

## 9. Operations

```text
SLI / SLO   booking API success >= 99.9% monthly; booking p95 target <= 500 ms
Alerts      error-budget burn; DB connection saturation; queue age > reminder
            lead time; backup failure; email bounce or suppression spike
Deploy      canary revision, then increase traffic; rollback on SLO breach
Runbooks    DB failover, queue replay, email outage, bad deploy, restore,
            tenant access incident
Cost        set budgets for compute, database HA, storage, egress, logs, and
            email; verify current prices and quotas before launch
```

Cloud Run allows traffic splitting and rollback between revisions; schema
changes still need expand-and-contract sequencing so old and new API revisions
can both run safely. [Cloud Run rollout documentation](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)

## 10. Decisions

```text
D1  Hosting model
    Context   : 30 gyms, about 20,000 members, small team (A1, A2)
    Options   : (a) managed PaaS  (b) serverless containers  (c) Kubernetes
    Chosen    : (b) Cloud Run
    Because   : estimated peak is 1.32 bookings/s and 46 reads/s; no stated need
                for cluster-level control.
    Gave up   : fewer low-level network and runtime controls than self-managed
                containers.
    Revisit if: steady-load cost or a required network feature fails the fit test.

D2  Relational database
    Context   : booking capacity must remain correct under concurrent writes (F1)
    Options   : (a) managed PostgreSQL HA  (b) self-run PostgreSQL VM
    Chosen    : (a) Cloud SQL PostgreSQL HA
    Because   : transactional row updates fit booking invariants; managed failover
                reduces routine database operations for the assumed team (A2).
    Gave up   : provider-specific operations and a higher bill than a single VM.
    Revisit if: measured primary limits fail the 2x launch load gate.

D3  Reminder delivery
    Context   : email must not block booking and should recover from provider
                outages (F2)
    Options   : (a) send inline  (b) Cloud Tasks plus email API
    Chosen    : (b)
    Because   : queued retries isolate email delay from the booking request.
    Gave up   : reminders can arrive late and task delivery can repeat.
    Revisit if: queue age exceeds the reminder window or delivery reporting is
                inadequate.
```
