<!-- scenario: S-22 | agent: codex | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 244 | skill: 1560a0d
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->

Production plan — standard depth.

**Keep Django as one application, use managed hosting and PostgreSQL, and put images in private object storage.** Your scale is manageable for three people; patient-data controls, storage growth, and recovery deserve more attention than application scaling.

AWS is a reasonable default, subject to your country’s hosting requirements. The plan below assumes scheduled reporting rather than emergency diagnosis.

Follows: modular monolith, least privilege, presigned uploads, transactional outbox, idempotent jobs, and staged releases.

**1. Requirements and sizing**

Known requirements: three-person team, Django, 200 clinics, 4,000 images/day, approximately 30 MB/image.

| Calculation | Result and implication |
|---|---|
| 4,000 × 30 MB | **120 GB/day** of new originals |
| 120 × 365 | **43.8 TB/year**, assuming full volume all year |
| Originals + one complete backup copy | **87.6 TB** at year end, before previews, versions, logs |
| 4,000 ÷ 86,400 | 0.046 uploads/second averaged across the day |
| Assumed 10-hour working day; 10× burst | 4,000 ÷ 36,000 × 10 = **1.1 uploads/second** |
| 1.1 × 30 MB | Approximately **33 MB/second** during that burst |
| Assumed two full downloads/image | 120 GB × 2 × 30 = **7.2 TB/month** outgoing traffic |

These use decimal units. Retention and downloads will drive the bill much more than image record counts.

Proposed targets, to agree before launch:

- **A1:** One approved primary region, spread across two availability zones.
- **A2:** 99.9% monthly application availability: 30 × 24 × 60 × 0.001 = approximately **43 minutes/month** unavailable.
- **A3:** Metadata API p95 below 500 ms, excluding file transfers; 95% of completed uploads validated within two minutes.
- **A4:** Recover database changes with at most five minutes’ loss and restore service within four hours for recoverable database incidents. Regional disaster recovery is a separate, tested target.
- **A5:** Originals remain immediately accessible initially; retention duration is unresolved.

Data model: clinics, users and memberships, cases, image objects, radiologist assignments, report revisions, and audit events. PostgreSQL stores relationships and permissions; object storage holds images. Index clinic/case lists and radiologist work queues. Reports need version checks to prevent concurrent edits overwriting one another.

**2. Hosting and how it runs**

Use **ECS Fargate**, with two Django web containers behind an Application Load Balancer and background workers running the same application image.

Start by testing web containers at 1 vCPU/2 GB each; size workers against actual image parsing memory. These are initial configurations, not capacity claims.

- Requests reach either healthy web container. Sessions live in PostgreSQL; local disks are disposable.
- Maintain two web tasks across zones. Scale on sustained CPU and request latency, with a maximum that protects database connections.
- Scale workers separately using queue age. Expensive image processing must not occupy web request workers.
- Deploy a new container revision, wait for health checks, then replace old tasks.
- ECS maintains the desired task count and supports zone distribution; exercise task loss and zone imbalance before launch. [ECS scheduling](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service_definition_parameters.html)

Use separate production and staging accounts, infrastructure as code, and the same tested image in both environments. Run migrations once as a deployment task, using backward-compatible schema changes.

Managed hosting still leaves your team responsible for permissions, application patches, migrations, recovery tests, monitoring, and incidents.

**3. Services that fit**

These are provisional suitability scores, not vendor benchmarks. Weights: workload fit 3, low operating burden 2, reliability 2, cost 1.5, portability 0.5, familiarity 1. Familiarity assumes no established cloud preference. Region, contracts, and data residency are mandatory gates before scoring.

```text
Role      Candidate              Fit Ops Rel Cost Port Team  Total / 50
Compute   Fargate                  5   4   4    3    4    3      40.5
          Managed-by-you VMs       5   2   3    4    5    3      36.5
Database  RDS PostgreSQL           5   5   4    3    5    4      44.0
          Self-run PostgreSQL      5   1   2    4    5    4      33.5
Images    S3                      5   5   5    4    3    3      45.5
          VM file storage         3   1   2    3    5    3      25.0
Jobs      SQS                     5   5   4    5    3    3      45.0
          Self-run RabbitMQ       5   2   3    4    4    3      36.0
```

For example, Fargate = 5×3 + 4×2 + 4×2 + 3×1.5 + 4×0.5 + 3×1 = 40.5.

Choose:

- **Fargate:** web and worker processes. Revisit if measured sustained compute costs justify operating VMs.
- **RDS PostgreSQL Multi-AZ:** transactional metadata and reports. Revisit sizing when query tuning cannot meet latency or connection targets.
- **S3:** original images, derived previews, report exports. Revisit storage classes when measured retrieval patterns justify them.
- **SQS:** validation, previews, notifications, and retryable work. Revisit if required job semantics exceed a simple queue.

Supporting services: Secrets Manager/KMS for secrets and encryption keys, CloudWatch for monitoring, and SES for generic notifications. Keep patient details out of email. Retain Django authentication with maintained MFA support initially; use named radiologist accounts and explicit assignments.

No cache is needed initially.

If another cloud is already familiar, the equivalent core stacks are:

| Role | AWS default | Azure | Google Cloud |
|---|---|---|---|
| Containers | ECS Fargate | Container Apps | Cloud Run |
| PostgreSQL | RDS PostgreSQL | Azure Database for PostgreSQL | Cloud SQL |
| Objects | S3 | Blob Storage | Cloud Storage |
| Jobs | SQS | Service Bus | Pub/Sub |

These require separate checks for worker behavior, regional availability, contracts, and recovery capabilities.

**4. Architecture, uploads, and backups**

```text
Clinic / radiologist browser
  |
  +-- HTTPS metadata --> Public load balancer, two zones
  |                         |
  |                  Private application network
  |                    +-- Zone A: Django web
  |                    +-- Zone B: Django web
  |                         |
  |                         +-- PostgreSQL primary + standby, two zones
  |                         +-- Outbox dispatcher --> SQS --> Workers
  |
  +-- Authorized direct upload/download --> Private S3 objects
                                                ^
                                                |
                                        Workers validate/process

Separate backup account
  +-- Protected database backups
  +-- Independent protected image copies
  +-- Recovery keys, inventory, infrastructure configuration
```

Keep the database private. Restrict app and worker identities separately. Use service endpoints where appropriate; avoid making one NAT gateway a dependency for both zones.

**Upload flow:**

1. Django verifies clinic membership and creates a pending image record with a random object key.
2. Browser uploads directly to S3 using scoped, short-lived authorization. Support resumable uploads for unreliable clinic connections.
3. Completion verifies actual size, checksum, and object version. A database transaction records the upload and a durable outbox job.
4. Workers validate file content, dimensions, and format in an isolated process. Only validated images become available.
5. Download authorization checks the current assignment before issuing a short-lived URL for the exact object version.

Presigned URLs are bearer credentials. They can be reused until expiry, and uploading to an existing key can replace an object; unique keys and recorded version IDs matter. [S3 presigned URL behavior](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

Preserve original diagnostic files byte-for-byte. Previews must be clearly distinguished from originals. If radiologists interpret images in your browser, validate the actual viewer and clinical workflow before launch.

**Backup policy:**

| Data | Proposed protection | Recovery objective |
|---|---|---|
| PostgreSQL/report revisions | 35-day point-in-time recovery; daily protected cross-account snapshots | ≤5-minute loss for PITR; ≤4-hour restore |
| Original images | Versioning plus independent, protected cross-account copies; monitor copy lag | Proposed ≤1-hour copy lag; verify through drills |
| Audit records | Restricted append-only collection with protected archival copies | Retention agreed with privacy/security owner |
| Previews | Regenerate from originals | Lower priority during recovery |

RDS supports automated backups and point-in-time recovery; Multi-AZ provides failover, which serves a different purpose. [RDS recovery](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/disaster-recovery-resiliency.html)

S3 versioning protects against accidental overwrites, but privileged deletion still needs separate protection. Use Object Lock for backup copies only after agreeing retention and deletion obligations. [S3 versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html), [S3 data protection](https://docs.aws.amazon.com/AmazonS3/latest/userguide/data-protection.html)

For regional recovery, copy both database backups and images to a second **approved** region. Without that, explicitly accept regional outages. A proposed regional target is 24-hour data loss/24-hour recovery, subject to a timed drill; do not assume restoring tens of terabytes fits that window.

Restore into isolation and reconcile database image references against object versions and checksums. Include encryption-key access and deletion records in drills.

**5. Edge cases and failure modes**

| Failure or edge case | Handling and proof |
|---|---|
| Clinic loses connection mid-upload | Resume/retry; pending status; expire abandoned multipart uploads |
| Upload succeeds but completion request fails | Idempotent completion plus reconciliation of pending records |
| Job delivered twice or worker crashes | Idempotency by image/version/job type; acknowledge after commit |
| Corrupt or malicious file | Quarantine; bounded parser memory/time; no sharing until validation |
| Wrong patient or case selected | Confirmation step; audited correction process; retain provenance |
| Radiologist loses assignment | Recheck every request; short URL lifetime bounds residual access |
| Two report edits collide | Optimistic version check; immutable finalized report and amendments |
| Database fails over | Reconnect; bounded retries for safe operations; staging failover test |
| Email is unavailable | Retry queue; work remains visible in application |
| Bad deployment or migration | Previous image available; compatible schemas; rehearsed rollback |

For access control, test cross-clinic access attempts explicitly—not just successful sharing. Require MFA for radiologists and administrators, encrypt traffic and storage, audit views/downloads/report changes, and exclude patient data and signed URLs from logs.

Before real patient data, determine applicable jurisdiction, contracts, retention, and incident obligations. If US HIPAA applies, execute the required BAA and verify every service handling protected information; eligible services do not make the application compliant automatically. [AWS HIPAA service guidance](https://aws.amazon.com/compliance/hipaa-eligible-services-reference/)

**6. Readiness gates**

Launch only with evidence for each gate:

| Gate | Required evidence |
|---|---|
| Privacy and clinical scope | Approved region, contracts, retention, sharing rules, viewer scope |
| Authorization | Tests proving clinic isolation, assignment revocation, and report permissions |
| Capacity | Sustained test at 2× assumed peak: about 2.2 uploads/s or 66 MB/s, plus browsing/report work |
| Failure recovery | Web task kill, database failover, worker restart, queue/email outage exercises |
| Backups | Timed database-and-image restore with checksum/reference reconciliation |
| Deployment | Staging promotion and rollback rehearsal; Django deployment checks pass |
| Operations | Alerts reach primary and backup responders; incident runbooks exercised |
| Cost | Region-specific calculator estimate and budget alerts |

Measure upload success separately from client network interruptions. A 30 MB upload over a 10 Mbps uplink takes at least 30×8÷10 = **24 seconds**, before overhead.

**7. Launch and rollback**

| Phase | Exit criterion | Rollback |
|---|---|---|
| Foundations | Accounts, deployment pipeline, permissions, monitoring established | Rebuild disposable infrastructure |
| Staging | All readiness gates pass with synthetic data | Restore staging; fix before advancing |
| Private production | Internal end-to-end upload → assignment → report passes | Return to previous release |
| Pilot: 5 clinics | One working week meeting targets; no unresolved isolation/integrity defects | Pause onboarding; preserve records and support existing work |
| Expand: 25 → 100 → 200 clinics | Review performance, support load, and cost at each step | Stop expansion; roll back faulty code |

These cohort sizes and observation periods are proposed launch controls.

If existing patient data must move, inventory and checksum it, bulk-copy images, rehearse database migration, then use a short write freeze for the final delta. Keep one authoritative writer. Prepare certificates before switching DNS and keep the old endpoint available through DNS cache expiry.

Rollback code against the current compatible database. **Do not restore an old database simply to undo a release**—that would discard newly uploaded cases and reports.

Proposed rollback triggers: API errors above 1% for five minutes, sustained p95 above one second, or immediately upon confirmed authorization/data-integrity failure.

Single-point-of-failure review:

| Component | Protection or accepted risk |
|---|---|
| Web tasks/zone | Two-zone deployment; task/zone-loss exercise |
| Database primary | Standby promotion; failover drill |
| Queue/object storage | Managed regional dependencies; outage remains possible |
| Region | Accepted outage unless approved secondary-region recovery is proven |
| Authentication, keys, DNS | Critical dependencies; recovery credentials and configuration tested |
| Deployment pipeline | Documented manual recovery using the last approved image |
| People | Primary and backup responder; two people able to restore service |

**8. Operations and costs**

Assign one person infrastructure/recovery ownership, one application/security ownership, and one clinic onboarding/support ownership, with cross-training.

Monitor upload completion, validation queue age, report-save success, API latency/errors, database connections, storage growth, backup lag, and access anomalies. Alert on user-visible failures and recovery gaps. Three people need an explicit support-hours agreement; emergency coverage requires additional staffing or a support partner.

For budgeting, calculate:

```text
Monthly cost =
  web + workers + load balancer + database
  + primary image GB-month + protected backup GB-month
  + download traffic + replication traffic
  + requests + encryption + logs + network + support
```

At full volume, each 30-day month adds **3.6 TB per retained copy**. At year end, budget for approximately 43.8 TB originals, another 43.8 TB for one backup copy, and roughly 7.2 TB/month downloads under the stated assumption. Additional regional copies add storage again.

Use the chosen region’s calculator for month 1 and month 12. Include versioned objects, retrieval fees, NAT traffic, and logs; these can materially change the estimate. [S3 pricing dimensions](https://aws.amazon.com/s3/pricing/)

During the first month, review actual traffic weekly, tune alerts, repeat a restore drill, and update the cost forecast. At 10× volume, originals become **438 TB/year**; storage economics and processing throughput are likely to need attention before the Django architecture does.

**9. Key decisions**

```text
D1  Managed containers
    Context   : Three-person team; A2 availability target.
    Options   : (a) Fargate  (b) Self-managed VMs
    Chosen    : (a)
    Because   : Two-zone service operation reduces infrastructure work for three people.
    Gave up   : Some cost efficiency and host-level control.
    Revisit if: Measured compute savings exceed the cost of owning VM operations.

D2  Managed relational database
    Context   : Assignments, clinic isolation, and report revisions need transactions.
    Options   : (a) RDS PostgreSQL Multi-AZ  (b) Self-run PostgreSQL
    Chosen    : (a)
    Because   : A2 and A4 require tested failover and recovery with a small team.
    Gave up   : Higher baseline cost and some administrative control.
    Revisit if: Tuned queries and larger instances cannot meet measured targets.

D3  Direct private object storage
    Context   : 120 GB/day of uploads and 43.8 TB/year of originals.
    Options   : (a) Upload through Django to disk  (b) Direct private S3 upload
    Chosen    : (b)
    Because   : Image transfer must not consume web workers or local disk capacity.
    Gave up   : More upload-state, authorization, and reconciliation logic.
    Revisit if: Required immediate revocation demands an authenticated download proxy.
```

Three answers would finalize this plan:

1. Which countries contain the clinics, patients, and radiologists? Default: one approved primary region; no cross-border backup until cleared.
2. How long must images remain available, and is reporting urgent? Default: immediate image access and scheduled, non-emergency reporting.
3. Do you have a cloud preference and monthly budget ceiling? Default: AWS managed services, with a region-specific estimate before committing.
