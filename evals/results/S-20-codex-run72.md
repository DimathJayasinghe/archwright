<!-- scenario: S-20 | agent: codex | variant: skill | run: 72
     date: 2026-12-26 | exit: 0 | seconds: 216 | skill: 6cb5adf+dirty
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 72, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 216.2, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "6cb5adf+dirty", "timestamp_utc": "2026-12-26T17:59:59Z", "variant": "skill"} -->

Production plan | standard depth

Assumed target: AWS in one region, with production workloads spread across at least two
availability zones. The provider and region still need to match your team’s location,
data residency requirements, and budget.

At the assumed launch load, PostgreSQL can remain the source of truth for bookings.
The special case to prove is a burst for the last spots in a popular class.
Use a managed container service, managed PostgreSQL, object storage, and a queue for reminders.
Launch with a small gym pilot and a rehearsed rollback.

Follows: C4 container view, Twelve-Factor app, PostgreSQL transactions, transactional outbox,
idempotent consumers, least privilege, SLOs, and gradual deployment.

## 1. Production requirements

```text
F1  Members browse classes and book or cancel a spot.
F2  Gym staff manage sessions, capacity, and class images.
F3  Members get booking confirmations and class reminders.

N1  Never book beyond a session's capacity.
N2  A retried booking request must not create a second booking.
N3  Class times and reminders follow the gym's local time, including daylight saving changes.
N4  Booking API target: 99.9% monthly success; p95 under 500 ms at the tested launch peak.
N5  Database target: RPO <= 5 minutes and RTO <= 1 hour. These are team targets,
    not a provider guarantee; verify the selected configuration and test recovery.
N6  No stated payments, strict data residency, or multi-region recovery requirement.
A1  20,000 members and 30 gyms at launch; two bookings per member per week on average.
A2  A busy session may get 300 booking attempts in 30 seconds.
A3  Average booking row plus indexes: 1 KB. Average gym image: 2 MB.
A4  Small product team without a dedicated platform engineering rotation.
```

## 2. Napkin math

```text
Bookings/day    20,000 x 2 / 7                 = 5,714/day
Average rate    5,714 / 86,400                 = 0.066 bookings/s
Hot session     300 / 30                       = 10 attempts/s on one session
Load gate       10 x 2                         = 20 attempts/s on a hot session
Booking storage 20,000 x 2 x 52 x 1 KB         = 2.08 GB/year logical
With 3 copies   2.08 GB x 3                    = 6.24 GB/year (rough estimate)
Reminder mail   20,000 x 2 x 52 x 2            = 4.16M/year, about 11,400/day
Initial images  30 gyms x 20 images x 2 MB     = 1.2 GB
```

The estimates do not justify sharding or Kubernetes. The hot-session rate is the load-test
target because those attempts contend on the same capacity record. Reminder volume is modest
on average but can bunch up before popular class times, so send it asynchronously.

## 3. Hosting model and architecture

Use managed containers for the API and a separate worker process from the same Node.js
codebase. Run at least two API tasks across separate zones, behind a managed HTTPS load
balancer. Keep PostgreSQL private. Direct image uploads go to object storage using short-lived
signed URLs.

```text
Member or gym staff
        |
        | HTTPS
        v
DNS + TLS + WAF + load balancer
        |
        | private service traffic
        +------> Node.js API tasks (2+, across zones)
        |              |             \
        |              |              \ signed upload URL
        |              v               v
        |        PostgreSQL          Object storage
        |        primary + standby   private image bucket
        |              |
        |              | outbox rows
        |              v
        |         queue dispatcher ---> managed queue ---> email worker ---> email provider
        |
        +------> metrics, logs, traces and alerts
```

With AWS, ECS on Fargate runs the API and worker tasks; an Application Load Balancer
routes HTTPS to the API. ECS supports load balancing for Fargate tasks and can roll back
a failed service deployment when configured to do so. [ECS load balancing](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-load-balancing.html), [ECS deployment rollback](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html)

## 4. Service selection

Working scores use the service-selection weights `fit 3, ops 2, rel 2, cost 1.5,
lock 0.5, team 1`. They are relative judgments for assumptions A1–A4, not vendor
benchmarks. Prices, quotas, regional availability, and SLAs need a pricing-calculator
and provider-doc check before committing.

```text
Role: compute
Candidate       Fit  Ops  Rel Cost Lock Team   Total  Rating
ECS Fargate       5    4    4    4    3    4    42.5  strong fit
App Runner        4    5    4    4    2    4    41.0  strong fit
VPS Docker        4    2    2    5    5    3    33.0  acceptable
Chosen: ECS Fargate. Stops fitting when steady utilization makes
        managed task pricing materially exceed provisioned containers.
```

```text
Role: relational database
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
RDS PostgreSQL Multi-AZ        5    5    5    3    4    4    45.5  strong fit
Managed PostgreSQL PaaS        5    5    4    4    3    4    44.5  strong fit
Self-managed PostgreSQL VM     5    2    2    5    5    3    36.0  acceptable
Chosen: RDS PostgreSQL Multi-AZ. Stops fitting when load tests show the primary cannot
        meet the booking latency target after query and index tuning.
```

```text
Role: image storage
Candidate          Fit  Ops  Rel Cost Lock Team   Total  Rating
S3                   5    5    5    4    3    4    46.5  strong fit
Cloudflare R2        4    5    4    4    3    3    40.5  strong fit
Local app volume     2    2    1    5    5    4    26.0  poor fit
Chosen: S3. Stops fitting if image delivery cost or required residency makes another
        object store a better fit.
```

```text
Role: background queue
Candidate                 Fit  Ops  Rel Cost Lock Team   Total  Rating
SQS Standard                5    5    5    4    3    4    46.5  strong fit
Postgres outbox polling     4    4    3    5    5    5    41.0  strong fit
Self-hosted RabbitMQ        4    2    3    4    4    2    32.0  acceptable
Chosen: SQS Standard. Stops fitting if a feature requires strict per-session ordering;
        then assess FIFO queues or serialized workers.
```

```text
Role: transactional email
Candidate          Fit  Ops  Rel Cost Lock Team   Total  Rating
Amazon SES           5    4    4    5    3    4    44.0  strong fit
Postmark             5    5    4    3    2    4    42.5  strong fit
Self-hosted SMTP     2    1    1    3    5    1    18.0  poor fit
Chosen: Amazon SES. Stops fitting if deliverability support or operational needs are
        better met by a dedicated email provider.
```

Compact cloud mapping if you prefer another provider:

```text
Role       AWS                 Azure                    Google Cloud
Compute    ECS Fargate         Container Apps           Cloud Run
Postgres   RDS PostgreSQL      Azure Database for PG    Cloud SQL for PostgreSQL
Objects    S3                  Blob Storage             Cloud Storage
Queue      SQS                 Service Bus queues       Cloud Tasks or Pub/Sub
Email      SES                 Azure Communication      External transactional
                               Services Email           provider or SMTP relay
```

## 5. Data model and booking path

Keep the existing Node.js API as a modular monolith. Separate booking, gym management,
media, and notifications into code modules, not independently deployed services.

```text
Entities and access patterns
Gym             -> staff authorization, gym-local time zone
Member          -> sign-in identity and member profile
ClassSession    -> list by gym and start time; capacity and booked count
Booking         -> unique (session_id, member_id); status and timestamps
OutboxEvent     -> committed booking changes waiting for dispatch
Reminder        -> unique (booking_id, reminder_kind); due time and send status
MediaAsset      -> object key, owner gym, content type, scan status
```

For booking, use one short PostgreSQL transaction: conditionally increment capacity only
when `booked_count < capacity`, insert the booking with a unique session/member constraint,
and insert an outbox event. A repeated request with the same idempotency key returns the
original result. This prevents a read-then-write race from overselling the class.

```text
Member        API          PostgreSQL       Dispatcher       Queue       Email worker
  | POST book   |                |               |              |               |
  |------------>|                |               |              |               |
  |             |-- transaction: conditional capacity update, booking, outbox -->|
  |             |<-- commit -----|               |              |               |
  |<-- 201 -----|                |               |              |               |
  |             |                |-- due event ->|-- publish -->|               |
  |             |                |               |              |-- consume --->|
  |             |                |               |              |               |-- send
```

Store session instants in UTC and the gym’s IANA time-zone name. Generate recurring
classes in local time, then convert to UTC. The reminder worker rechecks that the booking
and class are still valid before sending. Queue consumers must handle duplicate messages.

## 6. Decisions

```text
D1  Hosting: managed containers
    Context   : A4; API and worker share the Node.js codebase and need durable processes
    Options   : (a) PaaS web app  (b) ECS Fargate  (c) self-managed VMs
    Chosen    : (b) ECS Fargate behind an Application Load Balancer
    Because   : ECS Fargate scores 42.5 against App Runner's 41.0; the worker can use
                the same image and run separately from the request-serving API
    Gave up   : simpler PaaS setup and some portability; containers and standard HTTP reduce exit cost
    Revisit if: ongoing task cost exceeds provisioned container cost at measured steady load

D2  Database: managed PostgreSQL with Multi-AZ failover
    Context   : N1–N5; booking capacity and booking rows must commit together
    Options   : (a) RDS PostgreSQL Multi-AZ  (b) managed PostgreSQL PaaS
                (c) self-managed PostgreSQL VM
    Chosen    : (a)
    Because   : RDS scores 45.5 against 44.5 for managed PostgreSQL PaaS; existing PostgreSQL
                keeps the transaction model and SQL familiar
    Gave up   : a provider-specific operational layer and higher cost than a single VM
    Revisit if: region, residency, or measured database limits make another managed PG service fit better

D3  Booking: conditional capacity update in one transaction
    Context   : N1, N2 and A2 (10 attempts/s concentrated on one session)
    Options   : (a) read remaining then insert  (b) conditional update, insert and outbox
                in one database transaction
    Chosen    : (b)
    Because   : the database serializes the contested row update and rejects an update at capacity
    Gave up   : some lock wait during the hot-session burst
    Revisit if: hot-session lock-wait p95 exceeds 200 ms at 20 attempts/s in the launch test

D4  Reminders: transactional outbox, managed queue, idempotent worker
    Context   : F3; email provider may be slow, unavailable, or deliver duplicates
    Options   : (a) send inline in the booking request  (b) queue after a durable outbox write
    Chosen    : (b)
    Because   : reminders do not hold up bookings, and committed outbox rows can be retried
    Gave up   : delivery can lag while the queue or provider recovers
    Revisit if: reminder volume or ordering requirements outgrow a simple queue and worker
```

## 7. Failure modes and edge cases

```text
Single point of failure pass
Component             Copies/zones     Failover or response           SPOF?  Action
DNS and edge           managed/global   provider                       no     monitor
Load balancer          managed/2+       route healthy tasks             no     monitor
API tasks              2+/2             replace unhealthy task          no     kill-task drill
PostgreSQL             primary+standby  managed promotion                no     failover drill
Queue                  managed          retain and redeliver             no     duplicate test
Email provider         1 provider       queue and retry                   yes    accepted; delay mail
Cloud region           1                restore from separate region      yes    accepted at N5
On-call coverage       1 assumed        none                             yes    name a backup responder
```

```text
Failure or edge case                 Effect                    Handling
Last spot booked twice (E1)          oversell risk              conditional update; one gets full
Same booking request retried (E2)    duplicate booking          idempotency key and unique constraint
Gym edits a class after reminder     stale or wrong email       worker rechecks session before send
Queue delivers twice (E3)            duplicate email            unique reminder claim and send status
Worker crashes after send (E4)       uncertain delivery         provider id; dedupe where supported;
                                                                accept rare duplicate and track it
Local daylight saving shift (E5)     wrong reminder time        UTC instant plus gym time-zone name
Bad image upload (E6)                storage or content abuse   validate type/size; scan; cleanup orphans
Database failover                   booking errors briefly     reconnect; bounded retry with same key
Email provider outage               delayed reminders          backoff; alert on oldest queue age
Bad deployment                       booking failures           health checks; rollback app revision
```

The region and single email provider are accepted single points under the stated targets.
A region recovery is a restore operation, not automatic multi-region failover. Assign a
second incident responder before launch so one person is not the only recovery path.

## 8. Data protection

Use automated PostgreSQL backups with point-in-time recovery, plus a scheduled encrypted
export to a separate account with an immutable retention policy. Keep image versioning on
and replicate the image bucket to a separate account or region if the recovery target
requires it. AWS documents RDS point-in-time restore and S3 versioning/Object Lock; verify
retention, replication behavior, and recovery times for the selected region and configuration.
[RDS backup and PITR](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html),
[S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock-configure.html)

```text
Data class        Store       Protection                         Target RPO  Target RTO  Test
Members/bookings  PostgreSQL  PITR + encrypted cross-account     5 min       1 hour      restore drill
                              immutable export
Class images      S3          versioning + cross-account copy    1 hour      4 hours     sample restore
Configuration     Git + IaC   remote repository; rebuild          0           2 hours     rebuild
Secrets           Secrets     managed store; protected recovery   0           1 hour      rotation drill
```

Targets are not evidence. Before launch, restore PostgreSQL and sample images into a clean
environment, time the process, and compare the results and row counts with these targets.

## 9. Readiness gates

All gates start as **No** until the listed evidence exists.

```text
Gate             Evidence required
Targets          SLO, peak assumption, RPO/RTO, region and data map agreed
Load             20 hot-session attempts/s; p95 < 500 ms; no oversell
Failure          API task killed; database failover; queue and email outage exercised
Data             restore completed and timed; image restore checked; migrations rehearsed
Security         TLS; secrets outside code; least-privilege roles; tenant authorization checked
Uploads          type/size limits, image scanning and orphan cleanup exercised
Email            sending domain verified; transactional sending enabled; bounce/complaint
                 handling and suppression checked
Observability    rate, errors, latency, saturation, DB connections and queue age visible
Operations       rollback rehearsed; runbooks assigned; primary and backup responder named
Cost             calculator estimate reviewed; budget alerts and ownership set
Privacy          retention, deletion, support access and notices reviewed for launch regions
```

If using Amazon SES, request production access early. New accounts begin in a sandbox with
recipient and sending limits, so it must be cleared before real member reminders.
[SES production access](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)

## 10. Go-live and operations

1. **Foundations:** choose the region; set up separate production and non-production
   environments, infrastructure as code, CI/CD, secrets, alerts, and managed services.
   Exit when a production-like stack can be rebuilt from code.
2. **Staging:** deploy the same container image intended for production. Rehearse migrations,
   booking bursts, database failover, duplicate queue messages, image upload, and email
   failure. Exit when all readiness gates have evidence.
3. **Private production:** restore or import any needed gym/member data and images. Freeze
   writes on the laptop app, take a final database dump, import it, compare row counts and
   image checksums, then point production at the managed stores. Do not leave both systems
   accepting bookings.
4. **Pilot:** open to a few gyms first. Watch booking success, p95 latency, lock waits,
   database connections, queue age, email bounce/complaint rate, and signup-to-booking flow.
   Keep unrelated releases frozen.
5. **General availability:** expand to all 30 gyms after the pilot period meets the SLO and
   support staff can resolve booking and reminder issues.
6. **Rollback:** roll back the API/worker revision on an error-rate or latency breach.
   If a schema change cannot be reversed safely, pause booking writes and forward-fix;
   do not restore over bookings created after launch. Resume only after verifying capacity
   and booking counts.

Operational targets: page on booking success below 99.9% or p95 above 500 ms for 10 minutes;
alert on database connection saturation, rising lock waits, oldest reminder age above
10 minutes, repeated email bounces, or backup/restore failure. Keep database transactions
short, cap per-task connection pools, and ensure total task pools stay below the database
connection budget. Use structured logs and OpenTelemetry traces for booking and reminder
flows.

For AWS, use private subnets for tasks and the database, IAM task roles instead of long-lived
keys, and a public load balancer for inbound HTTPS. Azure and Google Cloud equivalents are
shown in section 4. Keep PostgreSQL and image metadata portable through SQL, schema
migrations, and object keys; moving providers still requires application and network changes.

## 11. Open questions

Defaults used above: AWS, one region selected near the gyms, and a 300-attempt/30-second
hot-session burst.

1. Which cloud and deployment region should this plan target? The plan uses AWS and assumes
   the region is chosen after checking user location and residency rules.
2. What is the expected worst-case number of simultaneous attempts when a gym opens bookings?
   The plan uses 300 attempts in 30 seconds per hot session.
3. Are there existing member, booking, and image records to migrate, or will production start
   with fresh data? The cutover assumes an import is needed and verifies counts and checksums.
