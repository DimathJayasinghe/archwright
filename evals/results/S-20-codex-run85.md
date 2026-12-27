<!-- scenario: S-20 | agent: codex | variant: skill | run: 85
     date: 2026-12-27 | exit: 0 | seconds: 105 | skill: 756f847
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 85, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 104.6, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:28:49Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions, transactional
outbox, idempotent consumers, OpenTelemetry, and SLOs.

Three-line summary: Keep the Node.js app as a modular monolith and run stateless containers.
Use managed PostgreSQL as the booking source of truth; put images and reminder work in managed
storage and a queue.
Start with a limited launch, prove booking contention and restore procedures, then open enrollment.

## 1. Production requirements

```text
F1  Members browse classes, book and cancel spots; gyms manage schedules and capacity.
F2  Booking never exceeds class capacity, even when the last spots are contested.
F3  A retried request has one effect; confirmations and reminders can be delayed briefly.
N1  Keep the existing Node.js and PostgreSQL stack; no platform was specified.
N2  Assume one launch region and a small team without dedicated platform engineers.
A1  20,000 members make 2 bookings/week: 40,000/week, about 5,700/day.
A2  Peak is 20x average; class opening is 1,000 attempts in 10 seconds.
A3  A booking row plus indexes is about 400 bytes; images average 1 MB.
A4  Target API availability is 99.9%; booking p95 under 500 ms outside contention.
    Treat these as proposed targets to confirm with the team.
A5  Reminder delivery target is within 5 minutes; missed or stale reminders are skipped.
```

## 2. Napkin math

```text
Bookings/day   20,000 x 2 / 7 = 5,714/day
Average rate   5,714 / 86,400 = 0.066 bookings/s
Peak rate      0.066 x 20 = 1.3 bookings/s across the app
Opening spike  1,000 / 10 s = 100 requests/s on a few class rows
Storage        5,714 x 400 B x 365 x 3 copies = 2.5 GB/year
Images         20,000 members x 1 MB = 20 GB per full member-image set
```

Normal traffic is small. The opening spike concentrates writes on a few capacity rows, so
database locking and client retries matter more than adding app servers. Image storage and
delivery are separate from the API.

## 3. Hosting model and production architecture

Use serverless containers for the API and a separate worker. Instances are disposable; keep
sessions, uploads, and jobs outside the container. Set a nonzero minimum instance count if cold
starts threaten the booking latency target. Cap maximum instances and database connections so
a traffic spike cannot exhaust PostgreSQL. Cloud Run supports containerized APIs and integrations
with Cloud SQL, Cloud Storage, and Cloud Tasks; verify regional availability and current limits
against provider docs. [Cloud Run overview](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run)

```text
Members / gym staff
        |
        | HTTPS
        v
+-------------------+       +-------------------+
| CDN / WAF / DNS   |------>| Node.js API       |
+-------------------+       | Cloud Run         |
                            +----+---------+----+
                                 |         |
                         SQL     |         | signed upload URL
                                 v         v
                       +---------+--+  +---+-------------+
                       | Cloud SQL  |  | Cloud Storage  |
                       | PostgreSQL|  | private images |
                       +-----+------+  +----------------+
                             |
                     booking + outbox
                             |
                             v
                       +-----+------+
                       | Cloud Tasks|
                       +-----+------+
                             |
                             v
                       +-----+------+       +----------------+
                       | Worker     |------>| Email provider |
                       | Cloud Run  |       +----------------+
                       +------------+

Zones: managed services configured for regional multi-zone availability where supported.
Boundary: production project, private database access, service identities, secrets manager.
```

## 4. Service selection

Weights for each role: workload fit 3, operations 2, reliability 2, cost 1.5,
portability 0.5, team fit 1. Scores are 1–5 assumptions for this workload. Totals are
the weighted sums; prices, quotas, and service guarantees must be verified with vendors.

```text
Role: compute
Candidate          Fit Ops Rel Cost Lock Team  Sum                              Total
Cloud Run            5   4   4    4    3    4  15 + 8 + 8 + 6 + 1.5 + 4       42.5 chosen
Render PaaS          4   5   3    4    3    5  12 +10 + 6 + 6 + 1.5 + 5       40.5
Self-run VM          4   1   2    5    5    3  12 + 2 + 4 + 7.5 + 2.5 + 3     31.0

Role: relational database
Candidate          Fit Ops Rel Cost Lock Team  Sum                              Total
Managed PostgreSQL   5   4   4    3    4    3  15 + 8 + 8 + 4.5 + 2 + 3       40.5 chosen
Self-run PostgreSQL  5   1   2    5    5    3  15 + 2 + 4 + 7.5 + 2.5 + 3     31.0

Role: object storage
Candidate          Fit Ops Rel Cost Lock Team  Sum                              Total
Cloud Storage        5   5   5    4    3    3  15 +10 +10 + 6 + 1.5 + 3       45.5 chosen
Local app disk       1   2   1    5    5    4   3 + 4 + 2 + 7.5 + 2.5 + 4     23.0

Role: reminder queue
Candidate          Fit Ops Rel Cost Lock Team  Sum                              Total
Cloud Tasks          4   5   4    4    2    3  12 +10 + 8 + 6 + 1 + 3         40.0 chosen
Self-run Redis queue 3   2   3    4    4    3   9 + 4 + 6 + 6 + 2 + 3         30.0

Role: email delivery
Candidate          Fit Ops Rel Cost Lock Team  Sum                              Total
Postmark             5   4   4    4    2    4  15 + 8 + 8 + 6 + 1 + 4         42.0 chosen
Self-run SMTP        3   1   2    4    5    2   9 + 2 + 4 + 6 + 2.5 + 2       25.5
```

Cloud Tasks is for reminder work, not booking consistency: PostgreSQL commits the booking and
outbox record first. Cloud Storage wins because uploads must survive container replacement.
Postmark is an example transactional email provider; verify deliverability features, regional
requirements, pricing, and the team’s preference before choosing it.

Compact cloud mapping: AWS can use ECS Express Mode, RDS PostgreSQL, S3, SQS, and SES; Azure
can use Container Apps, Azure Database for PostgreSQL, Blob Storage, Service Bus, and an email
provider; Google Cloud can use Cloud Run, Cloud SQL, Cloud Storage, Cloud Tasks, and an email
provider. Service names and feature parity should be verified against current vendor docs.

## 5. Go-live plan

```text
Phase             Exit evidence                         Rollback
Foundations        IaC, separate staging/prod, secrets   Stop promotion; fix infra
Staging            Load, failover, restore drills pass   Revert app revision
Private production Synthetic checks and dashboards pass Keep traffic closed
Limited launch     3 gyms for 1 week; SLOs hold          Disable signups; drain queue
General launch     Capacity and on-call ready            Close new bookings; rollback app
Hardening          First-month review and restore drill  Revert tuning changes
```

Readiness gates before limited launch:

- Load test at 2x the expected booking-opening spike: 200 requests/s, with no oversell.
- Kill an API instance and exercise a PostgreSQL failover in staging.
- Restore PostgreSQL and a sample of images; record actual restore time.
- Verify authorization across gym tenants, upload validation, rate limits, and secret handling.
- Confirm dashboards, alert routing, runbooks, cost estimate, support owner, and privacy/deletion
  process. Keep customer personal data out of staging.

Cutover: deploy production, verify synthetic booking and email flows, then invite the three gyms.
No existing production data migration is implied. If laptop data must be retained, export and
restore it into staging first, reconcile row counts and files, then repeat during a write freeze
before enabling production writes.

## 6. Request and reminder flows

```text
Booking
Member -> API: POST booking + Idempotency-Key
API -> PostgreSQL: transaction: conditional capacity update, booking, outbox row
PostgreSQL -> API: commit
API -> Member: booking result
Worker -> Queue: publish from outbox; retry safely
Worker -> Email provider: confirmation

Reminder
Scheduler -> PostgreSQL: find due reminders
Scheduler -> Queue: enqueue idempotent reminder task
Worker -> PostgreSQL: re-check booking and class status
Worker -> Email provider: send if still valid; mark outcome
```

Use a conditional capacity update or row lock in the same transaction as the booking insert.
Put a unique constraint on `(class_id, member_id)` and store idempotency keys. If the transaction
cannot claim a spot, return a clear full response. Never send email while holding a database
transaction open.

## 7. Failures and edge cases

```text
Component          Copies / failover         Test             SPOF?  Risk or action
API                2+ / health checks        instance kill    no     cap scale and DB pools
PostgreSQL         primary + standby         failover drill   no     brief booking interruption
Object storage     managed durability        sample restore   no     verify chosen region
Queue              managed retry             outage drill     no     reminders delayed
Email provider     one provider              outage drill     yes    reminders delayed; retry
Region             one region                restore drill    yes    regional outage recovery
Deploy pipeline    one CI path               rollback drill   yes    keep manual runbook
Only engineer      one known operator        runbook review   yes    assign a second responder
```

```text
Failure / edge case                 Handling
Database failover                   reconnect; retry only with same idempotency key
Two members take final spot         conditional update; one succeeds, one gets full
Email provider outage               bounded retry; skip reminder after class starts
Duplicate reminder task             unique booking/kind key and status re-check
DST or venue time-zone change       store UTC instant plus venue IANA time-zone name
Oversized or disguised image        size/type/dimension checks; strip metadata
Lost region                         restore in another region; recovery exceeds normal SLO
```

Data protection targets (proposed; prove in drills):

```text
Data            Backup and copies                         RPO    RTO   Tested
Bookings/users  PITR + daily backup + immutable copy      5 min  1 h   before launch
Images          versioning + cross-account/region copy    1 h    4 h   sample restore
Config/IaC      version control in separate remote        0      2 h   rebuild staging
Secrets         managed secret store; protect key access  0      1 h   rotation drill
```

Keep an immutable backup copy in a separate account. Database recovery targets depend on selected
service configuration and must be verified. Queue contents can be rebuilt from the outbox and
reminder schedule.

## 8. Operations and launch watch

Proposed SLOs: 99.9% monthly API availability; p95 under 500 ms for ordinary API calls; no
capacity oversell; reminders queued within 5 minutes under normal provider operation. 99.9%
availability allows about 43 minutes of monthly downtime.

Alert on API error rate and latency, database connections and lock waits, free storage, queue age,
email failures, and booking conversion. At launch, have a named incident lead and an engineer
watching dashboards; freeze unrelated deploys. The first month, compare actual booking peaks and
storage growth with the assumptions, tune caps, review alerts, and run a restore drill.

## 9. Decisions

```text
D1  Serverless containers for the API
    Context   : N1, N2; A2 gives a 100 requests/s opening burst
    Options   : (a) Cloud Run  (b) self-run VMs
    Chosen    : (a)
    Because   : handles burst scaling without a team-owned cluster or VM patch cycle
    Gave up   : provider-specific deployment and connection limits to verify
    Revisit if: sustained load makes per-use compute cost exceed provisioned capacity

D2  Managed PostgreSQL as booking authority
    Context   : F2 and A2; contested class capacity needs a transaction
    Options   : (a) managed PostgreSQL  (b) self-run PostgreSQL
    Chosen    : (a)
    Because   : one relational transaction enforces capacity and records the booking
    Gave up   : higher service bill than a laptop or single VM database
    Revisit if: measured database limits fail the 200 requests/s load gate

D3  Object storage and signed uploads
    Context   : A3; API instances are disposable
    Options   : (a) private object storage  (b) app-local disk
    Chosen    : (a)
    Because   : local disk is not shared or durable across instance replacement
    Gave up   : upload workflow and orphan cleanup need implementation
    Revisit if: image volume or delivery cost makes a different storage tier worthwhile

D4  Queue reminders via an outbox
    Context   : F1, A5; email latency must not hold booking requests
    Options   : (a) synchronous email  (b) outbox plus managed queue
    Chosen    : (b)
    Because   : provider outages delay messages without losing committed bookings
    Gave up   : eventual delivery and duplicate handling in workers
    Revisit if: reminder delay routinely exceeds the 5-minute target
```

## 10. Open questions

Defaults used above: Google Cloud as an example platform, one region, 99.9% API target, and
a 5-minute reminder target.

- Does your team already use AWS, Azure, or Google Cloud? That should decide the provider.
- Are payments, waitlists, or class-opening bursts larger than 1,000 attempts in 10 seconds in scope?
- What data residency, recovery-time, and monthly budget requirements should replace the proposed
  defaults?
