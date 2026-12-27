<!-- scenario: S-20 | agent: codex | variant: skill | run: 86
     date: 2026-12-27 | exit: 0 | seconds: 108 | skill: 756f847
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 86, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 108.1, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:28:52Z", "variant": "skill"} -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Production plan

Follows: C4 container view, Twelve-Factor App, PostgreSQL transactions, transactional outbox,
idempotent consumers, OpenTelemetry, and SLOs.

## 1. PRODUCTION REQUIREMENTS

```text
F1  Members can browse gyms/classes, book or cancel a place, and receive reminders.
F2  Gym staff can manage classes and view bookings for their gym.
N1  Booking API target: 99.9% monthly availability; p95 under 500 ms at launch peak.
N2  An accepted booking is not lost; target RPO <= 5 minutes and RTO <= 1 hour.
N3  Prevent double booking the last place; enforce gym-level authorization.
A1  One launch region; 20,000 members and 30 gyms; no special residency requirement.
A2  Average member makes 8 API calls/day; peak is 20x the daily average.
A3  Each member makes about one booking/month; booking row plus indexes averages 1 KB.
A4  Initial images average 1 MB; reminders are one per booking, with retries.
```

Non-goals: multi-region active-active, microservices, and a reporting warehouse. Choose the
deployment region after confirming where members and gyms are located.

## 2. NAPKIN MATH

```text
API calls/day : 20,000 x 8 = 160,000
average rate  : 160,000 / 86,400 = 1.85 requests/s
peak rate     : 1.85 x 20 = about 37 requests/s (A2)
               -> modest compute; test booking-release bursts separately
bookings/month: 20,000 x 1 = about 20,000
DB growth     : 20,000 x 1 KB = about 20 MB/month before indexes and other tables
               -> PostgreSQL is ample initially; monitor actual growth
initial media : assume 30 gyms x 20 images x 1 MB = about 600 MB
               -> object storage; don't store image bytes in PostgreSQL
```

The peak factor is an assumption, not a measured forecast. A class release that concentrates
bookings into a few minutes may exceed it; readiness testing should include that scenario.

## 3. HOSTING MODEL

Use managed containers in one region, spread across at least two availability zones where the
selected service and plan support it (verify against provider docs). Run at least two API
instances, behind a managed load balancer. The platform replaces unhealthy instances and deploys
new revisions gradually. Set a maximum instance count and database connection pool size so scale
out cannot exhaust PostgreSQL.

For a smaller team that wants less cloud setup, a reputable PaaS is a reasonable alternative.
Check its multi-zone behavior, backup/export path, private networking, and background-worker
support before choosing a plan.

## 4. SERVICE SELECTION

Default cloud mapping: AWS. Scores use fit, operations, reliability, cost, portability, and team
familiarity, weighted 3, 2, 2, 1.5, 0.5, 1 respectively. Scores are provisional because the
team's cloud experience and region are unknown. Verify service availability, plan limits, prices,
and SLAs against provider docs.

```text
Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit Ops Rel Cost Lock Team  Sum                          Total
ECS on Fargate                5   3   4    3    4    3  15 + 6 + 8 + 4.5 + 2 + 3     38.5 chosen
Cloud Run                     4   4   4    4    3    2  12 + 8 + 8 + 6 + 1.5 + 2    37.5
Stops fitting when: measured peak needs capabilities or regional features the service lacks.

Role: relational database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit Ops Rel Cost Lock Team  Sum                          Total
Managed PostgreSQL            5   4   4    3    4    3  15 + 8 + 8 + 4.5 + 2 + 3     40.5 chosen
Self-run PostgreSQL            5   1   2    4    5    2  15 + 2 + 4 + 6 + 2.5 + 2   31.5
Stops fitting when: measured write load or availability needs exceed the selected primary setup.

Role: object storage   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit Ops Rel Cost Lock Team  Sum                          Total
S3                            5   4   4    4    3    3  15 + 8 + 8 + 6 + 1.5 + 3    41.5 chosen
Self-run MinIO                4   2   3    4    5    2  12 + 4 + 6 + 6 + 2.5 + 2    32.5
Stops fitting when: media delivery cost or geography requires a different CDN/storage design.
```

Suggested AWS services: ECS/Fargate for API and worker containers, RDS for PostgreSQL,
S3 for images, SQS for reminder work, SES for email, and CloudWatch plus OpenTelemetry
instrumentation for operations. Keep PostgreSQL as the source of truth. Use an outbox table so
a committed booking and its reminder event cannot silently diverge.

AWS documents ECS service load balancing and Fargate operation, RDS backups, and S3 presigned
uploads; confirm the chosen region and plan details before committing. [ECS services](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_services.html),
[Fargate](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/AWS_Fargate.html),
[RDS backups](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html),
[S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html).

| Capability | AWS default | Azure equivalent | Google Cloud equivalent |
| - | - | - | - |
| Containers | ECS/Fargate | Container Apps | Cloud Run |
| PostgreSQL | RDS for PostgreSQL | Azure Database for PostgreSQL | Cloud SQL for PostgreSQL |
| Object storage | S3 | Blob Storage | Cloud Storage |
| Queue | SQS | Service Bus queues | Cloud Tasks or Pub/Sub |
| Email | SES | Communication Services Email | No direct equivalent assumed; verify |
| Monitoring | CloudWatch | Azure Monitor | Cloud Monitoring |

## 5. PRODUCTION ARCHITECTURE

```text
Member / gym staff
       |
       | HTTPS
       v
Managed DNS + TLS + load balancer
       |
       | private service traffic
       v
API containers (2+ instances, multiple zones)
       |                    \
       | SQL                  \ signed upload URL
       v                       v
Managed PostgreSQL          Private S3 bucket
       |
       | outbox dispatcher
       v
SQS reminder queue ---> Worker containers ---> Email provider
```

Keep the database and worker private; only the load balancer accepts public API traffic. Upload
images directly to S3 with short-lived signed URLs. Validate file type, size, and image dimensions
after upload; strip location metadata. Deliver public gym images through a CDN if usage warrants it.

## 6. FAILURE MODES

| Failure | User impact | Handling |
| - | - | - |
| API instance dies | Some requests fail briefly | Health checks, replacement, retry safe requests |
| Database failover | Connections drop; writes pause | Reconnect with bounded backoff; idempotent booking writes |
| Email provider outage | Reminders delayed | Queue retries with backoff; alert on oldest-message age |
| Queue/worker outage | Reminders delayed | Keep outbox records; replay after recovery |
| Single region outage | App unavailable | Accepted launch risk; restore in another region per runbook |
| Bad deploy or migration | Errors or data issue | Gradual rollout; expand/contract schema; rollback app |

```text
Component       Copies / zones       Failover             SPOF?  Fix or accepted risk
DNS / edge      managed              provider             no     verify selected plan
API             2+, multiple zones   health replacement   no     instance-kill gate
PostgreSQL      primary + standby    managed promotion    no     failover and restore drills
S3              managed             provider             no     versioning and restore sample
Queue           managed             provider             no     replay from outbox
Email provider  one service          queue holds work     yes    reminders may be delayed
Region          one                  restore elsewhere    yes    accepted for launch; RTO <= 1 h
On-call         named primary        documented backup    yes    name a second responder
```

Booking concurrency: reserve a place in one PostgreSQL transaction using a conditional capacity
update or a locked class row, then insert the booking. Add a uniqueness constraint for the
business rule (for example, one active booking per member and class). Use an idempotency key on
booking requests so client retries do not create duplicates.

Other cases to handle: a class is cancelled after reminders are queued (worker checks current
booking/class state before sending); a reminder runs late (skip or send according to an explicit
cutoff policy); two gyms share a staff account (authorize every request against the gym tenant);
uploads finish without a database row (periodic orphan cleanup); and local class times cross
daylight-saving changes (store UTC instants and the venue’s IANA time zone).

## 7. DATA PROTECTION

Set retention to meet the chosen RPO/RTO and privacy policy. Maintain an immutable backup copy
in a separate account. Test restores before launch.

| Data | Backup method | Copies / places | RPO | RTO | Tested |
| - | - | - | - | - | - |
| Members, gyms, bookings | Automated backup + PITR | primary, standby, separate-account copy | <=5 min | <=1 h | launch restore drill |
| Images | Versioning + cross-account/region copy | bucket plus protected copy | <=1 h | <=4 h | sample restore |
| Infrastructure | IaC in version control | two remote copies | 0 | <=2 h | rebuild staging |
| Secrets and keys | Managed secrets, protected recovery | separate recovery path | 0 | <=1 h | recovery drill |
| Queue | Rebuild from database outbox | queue plus source rows | replayable | <=1 h | replay drill |

## 8. READINESS GATES

Launch only when each gate has evidence or an owner accepts the named risk.

| Gate | Evidence required |
| - | - |
| Targets and peak agreed | SLO, RPO/RTO, and measured launch traffic scenario |
| Load proven | Booking-release test at 2x the agreed peak; latency and DB connections within targets |
| Failure proven | Kill an API instance; exercise DB failover and email outage handling in staging |
| Data safe | Backup configured; restore timed; image sample restored; migrations rehearsed |
| Secure | TLS; secrets manager; least-privilege service roles; tenant-isolation and booking authorization checked |
| Observable | Request rate, errors, latency, CPU/memory, DB connections, queue age and delivery errors visible |
| Operable | Named on-call and backup; rollback and recovery runbooks; rollback rehearsed |
| Cost bounded | Cost estimate and budget alerts set; verify prices and quotas with providers |
| Privacy ready | Data map, retention/deletion path, member-facing privacy terms reviewed |

## 9. GO-LIVE AND OPERATIONS

1. **Foundation:** create separate production and staging environments, IaC, CI/CD, secrets,
   monitoring, backups, and alert routing. Exit when staging deploys from the pipeline.
2. **Staging:** run booking concurrency, load, failure, restore, and migration rehearsals.
   Roll back the release if a gate fails.
3. **Private production:** deploy the production stack; verify health checks, backups, synthetic
   booking flow, and email delivery. Keep signups closed.
4. **Limited launch:** onboard a few gyms first. Watch booking errors, latency, DB connections,
   queue age, reminder delivery, and support reports. Pause onboarding if an SLO is breached.
5. **General availability:** open the remaining gyms after the limited period meets targets.
   Keep the previous app revision available for rollback.

Rollback trigger: booking error rate above 1% for 10 minutes, or p95 above 1 second for
10 minutes. Roll back the app revision, disable the affected feature flag, and preserve
database state; do not roll back a destructive migration without a restore plan. Keep unrelated
changes frozen during launch. In the first month, compare measured load with A2, tune capacity,
review alerts, and run another restore and failover drill.

## 10. DECISIONS

```text
D1  Hosting model
    Context   : A1 and the small launch workload in section 2
    Options   : (a) PaaS  (b) managed containers on AWS
    Chosen    : (b) ECS on Fargate with a load balancer
    Because   : about 37 peak requests/s (A2); containers give a clear path for API and worker
    Gave up   : More networking and IAM setup than a PaaS
    Revisit if: the team lacks AWS operations experience or measured load favors a simpler PaaS

D2  Relational database
    Context   : bookings need transactions and an authoritative capacity count
    Options   : (a) self-run PostgreSQL  (b) managed PostgreSQL
    Chosen    : (b) RDS for PostgreSQL, multi-zone configuration selected for the RTO
    Because   : A3 implies about 20,000 bookings/month; managed backups and failover reduce
                routine database operations
    Gave up   : Higher service cost and provider-specific operations; verify current pricing
    Revisit if: load tests show the primary is the bottleneck or regional recovery needs change

D3  Reminder delivery
    Context   : Email can be delayed without blocking a booking
    Options   : (a) synchronous email in booking request  (b) outbox plus queue and worker
    Chosen    : (b) transactional outbox, SQS, and an idempotent worker
    Because   : A4 makes reminder delivery an asynchronous side effect with retry needs
    Gave up   : Extra queue, worker, and monitoring to operate
    Revisit if: reminder volume is tiny and a simpler durable scheduler meets the delivery target
```

Open questions (defaults used above): Which cloud and region does the team already use? What is the
monthly infrastructure budget? How many booking requests can arrive in the busiest five-minute
class-release window?
