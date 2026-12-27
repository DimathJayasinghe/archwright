<!-- scenario: S-20 | agent: codex | variant: skill | run: 61
     date: 2026-12-26 | exit: 0 | seconds: 150 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 61, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 150.0, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:49:16Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions, transactional outbox, idempotent jobs, OpenTelemetry, and SLOs. Google Cloud service details checked against public docs on 2026-12-26.

## 1. Production requirements

```text
F1  Serve class schedules and bookings for 30 gyms and 20,000 members.
F2  Never book more members than a class has capacity for.
F3  Store gym/member images and send booking and reminder emails.
N1  Keep booking writes transactional and retry-safe.
N2  Target 99.9% monthly API availability; p95 under 500 ms normally.
N3  At the launch booking spike, booking p95 under 1 second.
N4  Database RPO 5 minutes and RTO 1 hour; image RPO 1 hour and RTO 4 hours.
A1  Members average 2 bookings each per week; busiest opening burst is
    2,000 members in 10 seconds.
A2  Use one region near the gyms; residency and legal requirements are not
    yet specified.
A3  The team has no stated cloud preference or cloud operations experience.
```

## 2. Hosting model

Use managed containers on Google Cloud Run. Package the existing Node.js API as a container; run the API and background worker as separate Cloud Run services. Cloud Run scales instances with demand and supports gradual traffic shifts and rollback to an earlier revision. Set minimum instances to avoid cold-start delays during expected booking windows, and cap maximum instances to protect PostgreSQL connection capacity. [Cloud Run overview](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run)

Use local, staging, and production environments. Keep production in a separate Google Cloud project, promote the same built image from staging, and manage infrastructure and database migrations through version control and the deployment pipeline.

## 3. Service selection

Scores are 1–5 using weights `fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1`. They are comparative estimates, not pricing or SLA claims. “Team 2” assumes no existing preference or experience; revisit after checking skills and region availability.

```text
Role: compute
Candidate          Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Run            5    4    4    4    3    2    40.5  strong fit
ECS Express Mode     4    3    4    3    4    2    34.5  acceptable
Top: Cloud Run = 5x3 + 4x2 + 4x2 + 4x1.5 + 3x0.5 + 2x1 = 40.5
Stops fitting when: required networking or runtime controls outgrow the
managed container service; revisit at that concrete requirement.

Role: relational database
Candidate                Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud SQL HA               5    4    4    3    3    2    39.0  acceptable
Self-run PostgreSQL VM     4    2    2    4    5    2    30.5  acceptable
Top: Cloud SQL HA = 5x3 + 4x2 + 4x2 + 3x1.5 + 3x0.5 + 2x1 = 39.0
Stops fitting when: measured primary CPU, lock waits, or storage growth
misses the SLO after query and index tuning.

Role: object storage
Candidate        Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Storage      5    5    4    4    3    2    42.5  strong fit
Self-run MinIO     4    2    3    4    5    2    32.5  acceptable
Top: Cloud Storage = 5x3 + 5x2 + 4x2 + 4x1.5 + 3x0.5 + 2x1 = 42.5
Stops fitting when: residency, egress, or lifecycle requirements fail the
region and cost review.

Role: job queue
Candidate           Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Tasks           4    4    4    4    3    2    37.5  acceptable
Self-run RabbitMQ     4    2    3    4    4    2    32.0  acceptable
Top: Cloud Tasks = 4x3 + 4x2 + 4x2 + 4x1.5 + 3x0.5 + 2x1 = 37.5
Stops fitting when: work needs durable stream replay or strict ordered
processing; revisit with that requirement.
```

Cloud Tasks provides at-least-once delivery, so workers must handle duplicate tasks safely. Cloud SQL regional HA uses primary and standby zones; the provider currently documents about 60 seconds of expected unavailability during failover, which still needs an application reconnect test. [Cloud Tasks delivery](https://docs.cloud.google.com/tasks/docs/dual-overview), [Cloud SQL HA](https://docs.cloud.google.com/sql/docs/postgres/high-availability)

Use Cloud Scheduler to wake a dispatcher, Cloud Tasks for asynchronous work, and a transactional email provider such as SendGrid after validating region, deliverability, and pricing. Establish a sending domain and handle bounce and complaint events before launch.

## 4. Production architecture

```text
Internet clients
  -> HTTPS edge / Cloud Run API
       -> Cloud SQL for PostgreSQL (private connection, regional HA)
       -> signed upload URL -> Cloud Storage
       -> transactional outbox
            -> dispatcher / Cloud Tasks -> Cloud Run worker -> email provider
Cloud Scheduler -> reminder dispatcher (authenticated request)
```

Keep the application as a modular monolith: booking, gym, member, image, and notification modules in one repository, with separate API and worker processes. The API and worker are stateless. Files and jobs live outside container disks.

For a booking, use one short database transaction: conditionally claim a seat only when capacity remains, insert the booking with a uniqueness constraint, and record an outbox event. Use an idempotency key on booking requests. Keep the database pool per instance fixed; ensure `max instances × pool size` stays below the database connection budget with room for migrations and operations.

Upload images directly to Cloud Storage with short-lived signed URLs. Keep metadata and upload status in PostgreSQL; validate actual content type, dimensions, and size after upload. Keep buckets private, strip location metadata, and serve images through a CDN if geography or measured egress makes it worthwhile. [Cloud Storage signed URLs](https://docs.cloud.google.com/storage/docs/access-control/signed-urls)

## 5. Failure modes and edge cases

```text
Component          Copies / zones       Failover or response              SPOF
DNS and edge       managed             provider routing                    no
API                autoscaled           replace unhealthy instance          no
PostgreSQL         primary + standby    zonal failover; reconnect clients    no
Cloud Storage      managed             restore/versioning plan              no
Cloud Tasks        managed             retry; worker deduplicates            no
Email provider     one provider         queue and retry; reminders delayed   yes
Cloud region       one region           restore from separate region         yes
Deploy pipeline    one CI service       documented manual deploy             yes
On-call coverage   name two responders  escalation and runbooks              yes
```

Accept delayed email during provider outages. Accept regional recovery being slower than the one-hour database RTO unless a second-region standby is funded and exercised. A single region and one email provider remain explicit risks.

```text
Failure / edge case                 Handling
Database failover                   reconnect with bounded retry; booking key
                                    makes client retry safe
Booking races for final seat        conditional update and unique constraint;
                                    one request succeeds
Duplicate or reordered job          idempotent worker; unique reminder key
Reminder after cancellation/time    re-check booking and class state before send
DST or venue time-zone change       store UTC instant plus venue time-zone name;
                                    generate recurrence in local venue time
Email provider outage/bounce        retry transient failures; suppress bad
                                    addresses; alert on queue age
Invalid or oversized upload         validate bytes and image dimensions; reject;
                                    clean orphaned uploads
One gym accesses another's data     tenant-scoped authorization on every object
```

## 6. Data protection

Targets below are proposed goals. Confirm retention and regional requirements before launch. Keep an encrypted, immutable backup copy in a separate project or account; verify whether a second cloud region is required for the intended recovery target.

```text
Data class       Store           Backup / copies                 RPO   RTO   Tested
Bookings, users  Cloud SQL HA    PITR + scheduled backup;         5m    1h    gate
                                 immutable export in other project
Images           Cloud Storage   versioning + cross-region        1h    4h    gate
                                 copy; immutable backup copy
Config           Git + IaC       two remote copies; rebuild        0     2h    gate
Secrets          Secret Manager  recovery access documented;       0     1h    gate
                                 rotation and key recovery tested
```

## 7. Readiness gates

Treat each as a launch blocker until evidence is recorded or an owner accepts a named risk.

```text
Gate                  Evidence required
Targets               SLO, booking burst, RPO/RTO, region and retention agreed
Capacity              2x assumed booking burst (400 requests/s) meets p95 target;
                      first bottleneck identified
Failure               Kill API instance; test database failover and email outage
Data                  Restore database and sample images; time recovery; rehearse
                      migrations on production-sized staging data
Security              No secrets in code; TLS; least privilege; tenant isolation;
                      upload validation; dependency findings reviewed
Observability         Request rate, errors, latency, saturation, DB health, queue
                      age, email failures and booking conversion visible
Operations            Alerts reach two named responders; rollback and top runbooks
                      exercised; budget alert set
Privacy               Data map, deletion path, retention, terms and privacy notice
                      reviewed for launch regions
Email                 Sending domain configured; production sending enabled;
                      bounce and complaint handling demonstrated
```

## 8. Go-live and rollback

1. **Foundation:** create cloud projects, IAM roles, network access, secrets, infrastructure code, CI/CD, dashboards, and alerts. Roll back by disabling new resources; no production data is involved.
2. **Staging:** deploy the production-shaped stack at smaller capacity; rehearse migrations, restore, failover, booking contention, and duplicate reminder processing. Fix or accept each gate with an owner.
3. **Private production:** deploy with no public member traffic; verify health checks, database access, email suppression, image permissions, and synthetic bookings.
4. **Limited launch:** onboard a few gyms first. Watch booking errors, latency, database lock waits, and queue age. Roll back API traffic to the prior revision if booking errors exceed 1% for 5 minutes or p95 exceeds 1 second for 10 minutes; these are proposed triggers.
5. **General launch:** expand gym access after a stable observation window and confirm capacity headroom. Keep the prior revision available; do not roll back a destructive migration without a restore plan.

For an existing laptop dataset, take a consistent PostgreSQL dump, restore it into staging first, compare row counts and key booking totals, then import to production in a planned window. Freeze writes during final copy, verify counts, switch the app, and retain the old instance read-only through the rollback window. If there is no production dataset yet, seed only required reference data and create accounts through normal flows.

## 9. Operations

Track monthly API availability, p95 latency, booking failure rate, database connections/CPU/lock waits, Cloud Tasks age and retries, image upload failures, email bounce rate, and cost. Alert on SLO burn, exhausted connection headroom, sustained queue age, failed backups, and restore/failover errors.

Assign an incident lead and a backup responder for launch day. Freeze unrelated changes during the launch window. In the first month, compare real traffic with the assumptions, tune instance and pool limits, review fired and missing alerts, and run a restore and failover drill. Price and SLA figures were not estimated here; verify against current provider pricing and service docs before approving a budget.

## 10. Decisions

```text
D1  Managed containers
    Context   : A3; one API and worker, launch burst assumption A1
    Options   : (a) Cloud Run  (b) self-managed VMs
    Chosen    : (a) Cloud Run
    Because   : a small team can deploy stateless containers without owning VM
                patching and scaling; 400 requests/s is the load gate
    Gave up   : less control over instance behavior and service-specific limits
    Revisit if: measured runtime or networking requirements exceed Cloud Run

D2  PostgreSQL as booking source of truth
    Context   : F2, N1; concurrent last-seat booking
    Options   : (a) Cloud SQL PostgreSQL HA  (b) self-run PostgreSQL VM
    Chosen    : (a) Cloud SQL PostgreSQL HA
    Because   : one transaction can enforce capacity and idempotency; A1 gives
                about 5,714 bookings/day, far below a sharding trigger
    Gave up   : HA costs more than a single-zone database; verify pricing
    Revisit if: tuned primary misses the latency or connection target at 10x

D3  Durable asynchronous reminders
    Context   : F3; provider outages must not block booking requests
    Options   : (a) send inline  (b) outbox, Cloud Tasks, worker
    Chosen    : (b) outbox and worker
    Because   : booking commits independently of email; duplicate delivery is
                handled idempotently
    Gave up   : reminders can be delayed, and add queue/worker operations
    Revisit if: measured queue lag exceeds the reminder window
```

**Open inputs that could change this plan:** launch region and data residency, expected image sizes and monthly traffic, existing cloud/team skills, and the required recovery target for a full regional outage.
