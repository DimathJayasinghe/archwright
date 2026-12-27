<!-- scenario: S-20 | agent: codex | variant: skill | run: 42
     date: 2026-12-26 | exit: 0 | seconds: 75 | skill: 6cb5adf
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 42, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 75.1, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:41:38Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions, transactional outbox, idempotent workers, OpenTelemetry, and SLOs.

Three-line summary: Keep the Node.js API as a modular monolith and host it with managed containers.
Use managed PostgreSQL for bookings, object storage for images, and a durable queue for reminders.
Launch with a limited group of gyms, prove recovery and booking behavior, then expand behind a rollback plan.

## 1. Production requirements

```text
F1  Serve schedules and bookings for 30 gyms and 20,000 members.
F2  Never book more members than a class's capacity.
F3  Store uploaded images and send confirmations and reminders.
N1  A booking retry must not create a second booking; class times must follow venue time zones.
N2  Initial target: 99.9% monthly API availability; booking p95 under 500 ms at expected peak.
A1  Assume 3 bookings/member/week: 20,000 x 3 / 7 = 8,571 bookings/day.
A2  Assume a 10x burst over average traffic: 8,571 / 86,400 x 10 = about 1 booking/s.
A3  Stress case: 5% of members hit a booking opening within 10 seconds:
    20,000 x 0.05 / 10 = 100 requests/s, concentrated on a few classes.
A4  Assume 400 bytes per booking including indexes; image volume and region are not yet known.
```

## 2. Hosting model

Use serverless containers in one region with multiple zones where the provider supports it. The platform runs the container image, routes requests to healthy instances, and scales instance count within configured limits. Deploy a new revision gradually, then shift traffic; keep the previous revision available for rollback.

Keep the app stateless. Store session state in PostgreSQL or a managed identity service, and files in object storage. Set a fixed PostgreSQL pool size per instance and cap instance count so app connections remain below the database connection limit. Verify provider behavior, quotas, regional availability, and pricing before choosing a tier.

## 3. Service selection

Weights: workload fit 3, operations 2, reliability 2, cost 1.5, portability 0.5, team fit 1.
Scores are 1–5 assumptions for this workload; totals are out of 50.

```text
Role: compute
Candidate                 Fit Ops Rel Cost Lock Team Total
Managed serverless container 5   4   4    4    3    4   42.5
Small PaaS                   4   5   3    4    2    5   40.0
Self-managed VMs             4   2   3    4    5    3   33.5
Chosen: managed serverless container.
Stops fitting when: measured steady-load pricing exceeds always-on containers.

Role: relational database
Candidate                 Fit Ops Rel Cost Lock Team Total
Managed PostgreSQL HA         5   5   4    3    4    4   44.0
Self-managed PostgreSQL       5   2   2    5    5    3   35.5
NoSQL database                2   4   4    4    2    2   31.0
Chosen: managed PostgreSQL HA.
Stops fitting when: tested write throughput or storage headroom misses targets.

Role: background work
Candidate                 Fit Ops Rel Cost Lock Team Total
Managed durable queue         5   5   4    4    3    4   44.0
Database-backed job table     4   3   3    5    5    4   37.5
Self-managed message broker   4   2   3    4    4    2   31.5
Chosen: managed durable queue.
Stops fitting when: reminder volume or workflow needs exceed queue features.

Role: images
Candidate                 Fit Ops Rel Cost Lock Team Total
Managed object storage        5   5   5    4    4    4   47.0
Local app disk                2   2   1    5    5    4   26.5
Chosen: managed object storage.
Stops fitting when: residency or processing needs require a different storage tier.
```

## 4. Production architecture

```text
Members and gym staff
        |
        | HTTPS
        v
DNS + CDN/WAF
        |
        | HTTPS, health-checked routing
        v
Managed container service (private app instances, multiple zones)
        |                         \
        | SQL over private link    \ short-lived upload URL
        v                           v
Managed PostgreSQL HA          Private object storage
        |
        | booking + outbox transaction
        v
Outbox worker -> durable queue -> email worker -> email provider
                     ^
                     |
             managed scheduler
```

Use one cloud account/project for production, separate from staging. Keep the database and storage private; allow app access through private connectivity where available. Send image bytes directly from clients to storage using short-lived signed upload URLs. Use the provider’s CDN for public class images if image traffic warrants it.

Cloud mapping (verify service names, region support, limits, and prices against provider docs):

```text
Role                 AWS                         Azure
Compute              ECS/Fargate or App Runner   Container Apps
PostgreSQL           RDS PostgreSQL              Azure Database for PostgreSQL
Object storage       S3                          Blob Storage
Queue                SQS                         Service Bus queues
Scheduler            EventBridge                 Logic Apps or Functions
Secrets/monitoring   Secrets Manager/CloudWatch  Key Vault/Azure Monitor

Role                 Google Cloud
Compute              Cloud Run
PostgreSQL           Cloud SQL for PostgreSQL
Object storage       Cloud Storage
Queue                Cloud Tasks or Pub/Sub
Scheduler            Cloud Scheduler
Secrets/monitoring   Secret Manager/Cloud Monitoring
```

## 5. Failures and edge cases

```text
Component             Copies/zones       SPOF?  Handling and proof
API instances         2+, multi-zone     No     Health checks; kill-instance staging test
PostgreSQL            primary + standby  No     Automatic failover; rehearse reconnects
Object storage        Managed service    No*    Versioning and separate-account backup
Queue                 Managed service    No*    Retry, dead-letter queue, age alert
Email provider        One provider       Yes    Queue holds reminders; delayed-email risk accepted
Region                One region         Yes    Restore in another region; not instant failover
On-call coverage      At least 2 people   Yes    Named backup and escalation runbook
```

`*` Verify the selected tier’s redundancy and recovery behavior with the provider.

```text
Failure or edge case             Effect                    Control
Two members claim last spot      Oversell or conflict       Conditional update in one DB transaction
Client retries after timeout     Duplicate booking          Idempotency key + unique constraint
Email provider is unavailable    Delayed reminders           Retry with backoff; skip stale reminders
Class is moved or cancelled      Wrong reminder             Recheck booking/session before sending
DST changes at venue             Wrong local class time      Store UTC instant and venue IANA zone
Image upload is partial/invalid  Orphan or unsafe file       Validate type/size; cleanup pending uploads
DB failover drops connections    Booking errors             Bounded reconnect; retry same idempotency key
```

## 6. Data protection

```text
Data             Backup and copies                         RPO    RTO    Test
Bookings/users   Managed backups + PITR; immutable copy     5 min  1 h    Restore before launch
Images           Versioning + separate-account copy         1 h    4 h    Sample restore before launch
Config           IaC and pipeline config in version control 0      2 h    Rebuild staging
Secrets          Managed secret store; protected recovery   0      1 h    Recovery procedure
```

These are proposed targets, not provider guarantees. Confirm that backup frequency, retention, cross-region copy, and immutable storage meet them. Restore into a fresh environment and compare row counts and sample records before launch.

## 7. Readiness gates

```text
Gate                 Required evidence
Targets               Owners agree on SLO, RPO/RTO, region, and peak assumption
Booking correctness   Concurrent last-seat attempts produce exactly one winner
Load                  Staging sustains 2x the 100 requests/s stress case at target latency
Recovery              Database restore is timed; app reconnects after DB failover
Security              TLS, least privilege, upload limits, tenant checks, no code secrets
Observability         Error/latency/saturation dashboards; alerts reach named responders
Operations            Rollback and top failure runbooks rehearsed by two people
Cost                  Provider calculator estimate and budget alerts reviewed
Privacy               Data retention, deletion, and member-facing notices agreed
```

## 8. Go-live and cutover

1. **Foundation:** Choose the cloud and region, create separate staging and production
   environments, configure identity, networking, secrets, infrastructure as code, and CI/CD.
   Exit when a clean pipeline deploys the same artifact to staging.
2. **Staging:** Exercise booking contention, upload validation, email retries, failover, restore,
   and the load gate. Fix failures and record the measured capacity.
3. **Private production:** Deploy production, apply backward-compatible migrations, verify
   synthetic booking and upload flows, and confirm alerts.
4. **Limited launch:** Invite a few gyms. Watch booking errors, latency, database connections,
   queue age, email delivery, and support reports. Roll back to the previous app revision if
   error rate or booking correctness breaches the agreed threshold.
5. **General launch:** Add gyms in batches after the limited-launch window is clean. Keep the
   previous revision and database restore point available.

For any existing data, use a rehearsed export/import, verify counts and samples, and freeze writes
during the final copy if needed. Lower DNS TTL before switching domains; keep the previous endpoint
available until caches expire. Avoid destructive schema changes during launch.

## 9. Operations

Initial SLOs: 99.9% monthly API availability and booking p95 below 500 ms at expected peak.
At 99.9%, the monthly error budget is about 43 minutes (30 x 24 x 60 x 0.001).

Alert on API errors and latency, database connections/CPU/disk, queue age and dead letters,
email failures, upload errors, and backup/restore status. Use structured logs and OpenTelemetry
traces with request and booking IDs; do not log tokens or unnecessary personal data.

Name a launch incident lead and backup. Freeze unrelated changes during launch. In the first
month, compare real traffic with A1–A3, tune instance and connection limits, run a restore drill,
and review alerts and cost against the estimate.

## 10. Decisions

```text
D1  Managed containers
    Context   : A1–A3; small team moving from one laptop to production
    Options   : (a) serverless containers  (b) managed Kubernetes
    Chosen    : (a)
    Because   : A3 is 100 requests/s; no stated need for custom cluster scheduling
    Gave up   : fewer networking and runtime knobs than Kubernetes
    Revisit if: several independently scaling services or a platform team appears

D2  Managed PostgreSQL
    Context   : F2 and A3; bookings need transactions and capacity enforcement
    Options   : (a) managed PostgreSQL  (b) self-managed PostgreSQL
    Chosen    : (a), with a standby in another zone
    Because   : a conditional update can enforce capacity at the concentrated A3 spike
    Gave up   : provider cost and provider-specific failover behavior
    Revisit if: tested database throughput misses the target after query/index tuning

D3  Durable queue for reminders
    Context   : F3; email delivery can lag or fail independently of booking
    Options   : (a) send inline  (b) enqueue from a transactional outbox
    Chosen    : (b)
    Because   : booking commits need not wait for the email provider
    Gave up   : extra worker, queue, and duplicate-delivery handling
    Revisit if: reminders are removed or a measured job volume fits a simpler worker
```

**Open choices:** cloud provider and region; expected image sizes/retention; whether members can
self-register or need an external identity provider. The plan assumes one region and a modest
launch burst; those choices can change costs and data-residency requirements.
