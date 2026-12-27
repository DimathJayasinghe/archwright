<!-- scenario: S-20 | agent: codex | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 94 | skill: 062b458
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 93.5, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:18:22Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: modular monolith, AWS managed services, PostgreSQL transactions, transactional outbox, idempotent jobs, blue-green or rolling deploys, and SLO-based operations.

## 1. Production requirements

```text
A1  Launch has 30 gyms and 20,000 members.
A2  Each member makes 2 app actions/day; each action averages 3 API calls.
A3  Peak traffic is 6x the daily average; bookings may create sharper short bursts.
A4  One region is acceptable; no residency or compliance requirement was specified.
A5  A small team needs managed operations and can accept a brief recovery window.
N1  Keep the existing Node.js API and PostgreSQL; avoid microservices at launch.

Targets to agree before launch:
- API availability: 99.9% monthly; about 43 minutes of error budget/month.
- p95 API latency: under 500 ms for normal requests, excluding email delivery.
- Booking writes: no double booking of the last class spot.
- Data recovery: RPO <= 5 minutes and RTO <= 60 minutes.
- Reminders: queued and retried; delivery can be delayed during email-provider outages.
```

## 2. Napkin math

```text
20,000 members x 2 actions/day x 3 requests/action = 120,000 requests/day
120,000 / 86,400 seconds/day = 1.39 requests/second average
1.39 x 6 peak factor = 8.34 requests/second expected peak
```

This is modest API load. Start with two app instances across availability zones and
load-test them; do not add Kubernetes, Redis, or read replicas without evidence.

For reminders, an upper bound of one reminder per member per day is:

```text
20,000 reminders/day / 86,400 = 0.23 reminders/second average
```

A queue smooths scheduled bursts and isolates email-provider delays. Storage and image
egress cannot be estimated without upload size and retention assumptions; set upload
limits and measure before sizing. Verify all service limits and prices against provider
documentation and calculators.

## 3. Hosting model and production architecture

Use a managed application platform for the API, with managed PostgreSQL and object
storage. The platform runs the build as app instances, routes traffic to healthy
instances, and can add instances when configured thresholds are reached. A deployment
starts the new version, checks health, then shifts traffic. Confirm multi-zone support,
scaling behavior, and plan limits for the selected tier before committing.

```text
Members / gym staff
       |
       | HTTPS
       v
DNS + TLS + WAF
       |
       | web requests
       v
Load balancer / managed app platform
  |                 |
  |                 +--> Node.js API instances in 2+ zones
  |                           |
  |                           +--> Managed PostgreSQL
  |                           +--> Queue --> Reminder worker --> Email provider
  |                           +--> Object storage
  |
  +--> CDN --> Public class images from object storage

Separate production account/project:
logs, metrics, secrets, backups, CI/CD, infrastructure as code
```

Booking capacity changes must be transactional: lock or conditionally update the class
capacity and create the booking in the same PostgreSQL transaction. Store uploads in
object storage and serve them through a CDN. Use signed uploads and keep buckets private.

## 4. Service selection

Weights for every role: fit 3, operations 2, reliability 2, cost 1.5,
portability 0.5, team familiarity 1. Scores are 1 to 5; totals are out of 50.
Scores are planning judgments for this workload, not vendor guarantees.

```text
Role: compute
Candidate                 Fit Ops Rel Cost Lock Team Total
AWS Elastic Beanstalk       4   4   4    4    4    4  40.0
AWS ECS on Fargate          5   3   4    3    4    3  38.5
Chosen: Elastic Beanstalk. Stops fitting when deployment controls or scaling needs
outgrow its model, or its measured limits fail the 2x peak-load gate.

Role: relational database
Candidate                 Fit Ops Rel Cost Lock Team Total
AWS RDS for PostgreSQL      5   5   4    3    4    4  43.5
Self-managed PostgreSQL VM  4   1   2    5    5    2  30.0
Chosen: RDS PostgreSQL. Stops fitting when measured write load, connection count,
or recovery objectives exceed the selected configuration.

Role: object storage
Candidate                 Fit Ops Rel Cost Lock Team Total
AWS S3                      5   5   5    4    3    4  46.5
Local disk on app instances 2   2   2    5    5    3  27.0
Chosen: S3. Stops fitting if file size, request rate, residency, or egress cost
exceeds the verified service limits or budget.

Role: async reminder queue
Candidate                 Fit Ops Rel Cost Lock Team Total
AWS SQS                     5   5   4    4    3    3  43.5
PostgreSQL outbox polling   4   3   3    5    5    5  39.0
Chosen: SQS with an outbox in PostgreSQL. Stops fitting when queue age or delivery
rate misses the reminder freshness target.

Role: transactional email
Candidate                 Fit Ops Rel Cost Lock Team Total
Postmark                    5   5   4    3    2    4  42.5
AWS SES                     4   4   4    5    3    3  40.0
Chosen: Postmark for simpler product email operations. Stops fitting if its verified
regional, deliverability, or cost constraints fail requirements.
```

A practical default is AWS for compute, database, storage, queue, network, and
monitoring, with a dedicated email provider. Confirm provider availability in the
chosen region, plan-level zone support, limits, and current pricing. For Azure, map
these roles to App Service or Container Apps, Azure Database for PostgreSQL, Blob
Storage, Service Bus, and Azure Monitor. For Google Cloud, map them to Cloud Run,
Cloud SQL for PostgreSQL, Cloud Storage, Pub/Sub or Cloud Tasks, and Cloud Monitoring.
Treat those as alternatives to score against team familiarity and regional availability.

## 5. Failure modes and edge cases

```text
Component             Copies / zones       Failover or response       SPOF?
API                   2+ / 2 zones         health check + replace     no
PostgreSQL            primary + standby    managed failover; reconnect yes, brief
Queue                 managed              retain/retry work           no
Email provider        1 provider           queue and retry             yes, accepted
Region                1                   restore in another region   yes, accepted
On-call coverage      name 2 people        escalation/runbook          yes until staffed
```

The accepted risks are email delay during provider outage, and regional recovery taking
up to the RTO. A single engineer is an operational single point of failure; arrange a
second responder or explicitly accept slower incident response.

```text
Failure / edge case                 Handling
Two members claim last spot         Transactional capacity update; one succeeds.
Client retries after timeout        Idempotency key prevents duplicate booking.
Booking saved, reminder enqueue fails Transactional outbox; worker retries delivery.
Email provider is unavailable       Queue holds reminders; capped retry with backoff.
Class time or venue timezone changes Store UTC instant plus venue timezone; update job.
Gym user accesses another gym       Enforce tenant authorization on every request.
Upload has false extension / huge   Validate content and size; signed upload, scan.
Migration overlaps old API version  Expand-and-contract schema migration.
```

## 6. Data protection

```text
Data             Backup / copies                         RPO       RTO       Restore test
PostgreSQL       Automated PITR + separate immutable copy <= 5 min  <= 60 min Before launch
Images           Object versioning + separate copy       <= 24 hr  <= 4 hr  Before launch
Configuration    Versioned infrastructure and secrets    <= 24 hr  <= 4 hr  Before launch
```

Use 3-2-1: production data, a separate backup copy, and an immutable copy in a
separate account or project. Confirm actual recovery points and times with the selected
tiers. Restore the database and a sample of images before launch, then time the process.

## 7. Readiness gates

```text
Gate                 Evidence required
Targets              SLO, RPO, RTO, expected peak, and budget owner recorded.
Load                 Staging passes 2x expected peak; bottleneck documented.
Failure              Kill an API instance; test database failover and email outage.
Data                 Backup restore timed; migrations rehearsed against a copy.
Security             TLS, managed secrets, least privilege, authorization checks,
                     upload limits and dependency review complete.
Observability        Rate, errors, latency, saturation, DB, queue-age dashboards;
                     alerts reach a named responder.
Operations           Rollback rehearsed; booking, DB, queue, and provider runbooks ready.
Cost                 Provider calculators reviewed; budget alerts set.
Privacy              Data map, retention, deletion, and user notice reviewed.
```

Do not open general registration until each gate is passed or a named owner accepts
the specific risk.

## 8. Go-live and cutover

1. **Foundation:** Create separate production and staging environments, infrastructure
   as code, CI/CD, secrets, dashboards, and alerts. Roll back by disabling the new
   environment before it receives users.
2. **Staging:** Deploy the same artifact intended for production. Exercise migrations,
   load, instance replacement, failover, and reminder retries. Fix issues and repeat.
3. **Private production:** Deploy production infrastructure and verify health checks,
   backups, email authentication, TLS, and synthetic booking flows.
4. **Limited launch:** Enable a few gyms behind a feature flag. Watch booking errors,
   latency, database connections, queue age, and conversion for an agreed observation
   period.
5. **General availability:** Expand in cohorts only while SLOs hold and capacity has
   tested headroom. Keep the old entry point or maintenance route available until the
   new path is stable.

If there is existing booking data, rehearse a consistent export/import and verify row
counts and sample records. Freeze writes for final cutover unless a tested replication
path exists. Lower DNS TTL ahead of the switch, keep the old target available until
cached records expire, and raise TTL after stability.

Rollback trigger: pause cohort expansion and route traffic back if booking errors or
latency breach the agreed launch threshold for the agreed duration. Preserve bookings
created after cutover and reconcile them before switching writes back; do not simply
restore an older database over newer bookings. Email already sent cannot be rolled back.

## 9. Operations

Set alerts on user-facing symptoms and resource saturation: API error rate and p95,
database connections/CPU/storage, queue age, failed reminder rate, and backup failures.
Use structured logs with request and booking IDs; avoid logging sensitive member data.
Assign an incident lead and freeze unrelated changes during launch.

In the first month, compare actual peak traffic and image egress with the assumptions,
tune instance and database sizing, review alerts, and run another restore drill. Estimate
cost using current provider calculators; prices, quotas, SLAs, and plan features must be
verified against provider docs before approval.

## 10. Decisions

```text
D1  Managed app platform
    Context   : A1, A5; expected peak is about 8.34 requests/second.
    Options   : (a) Elastic Beanstalk  (b) ECS on Fargate
    Chosen    : (a)
    Because   : A5 favors less platform operations at this launch scale.
    Gave up   : Less direct control over container scheduling and deployment details.
    Revisit if: platform limits fail the 2x peak gate or deployment needs require ECS.

D2  Managed PostgreSQL
    Context   : N1; bookings require atomic capacity changes.
    Options   : (a) RDS PostgreSQL  (b) PostgreSQL on a VM
    Chosen    : (a)
    Because   : A5 values managed backups and failover; the score is 43.5 vs 30.0.
    Gave up   : Higher service cost and provider-specific operational controls.
    Revisit if: measured database load or recovery goals outgrow the chosen tier.

D3  Async reminders
    Context   : Reminder bursts and provider outages must not block bookings.
    Options   : (a) SQS + database outbox  (b) PostgreSQL outbox polling
    Chosen    : (a)
    Because   : Queue buffering isolates the booking path from email delays.
    Gave up   : Another service, retry policy, and duplicate-delivery handling.
    Revisit if: queue age or reminder freshness misses the agreed target.
```

## 11. Open questions

Defaults used above: one AWS region, a small team, no stated regulatory or data-residency
constraint, and reminders that may be delayed during provider outages.

- Which cloud does the team already use, if any?
- What are the typical and maximum image sizes, and how long should images be retained?
- What recovery window and monthly infrastructure budget can the team accept?
