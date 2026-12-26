<!-- scenario: S-22 | agent: codex | variant: skill | run: 2
     date: 2026-12-26 | exit: 0 | seconds: 98 | skill: b35a469
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "276fa63c066d47a93175180a0dea776d158ba83a1a8f1f5c6ecef15b053d5f7e", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-22", "scenario_file_sha256": "da3e441e90b208e199ddbccc48cc6e629881d4842650237ed38adb1dec371eb1", "seconds": 97.5, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:24:33Z", "variant": "skill"} -->

Production plan

Follows: C4 container view, modular monolith, Twelve-Factor app, least privilege,
3-2-1 backups, canary rollout, and measurable SLOs.

## 1. Production requirements

- F1: Clinics upload X-rays and share them with assigned outside radiologists, who
  return reports.
- N1: 4,000 uploads/day at about 30 MB each; 200 clinics in year one; three-person
  team. Keep this as one Django application.
- N2: Protect patient images and reports. Confirm applicable privacy law, residency,
  retention, and contractual requirements before choosing a region or signing
  provider agreements.
- A1: No cloud provider, region, budget, or availability target was specified. I use
  AWS as a concrete example, one region with multiple availability zones, and a
  99.9% monthly app availability target. Verify provider limits, SLAs, and prices.
- A2: Allow one radiologist download per image for baseline egress estimates; actual
  sharing may create more downloads.

## 2. Napkin math

- Incoming data: `4,000 x 30 MB = 120,000 MB = 120 GB/day` (decimal units).
- Average upload rate: `4,000 / 86,400 = 0.046 uploads/second`. With an assumed
  10x burst, plan for `0.46 uploads/second`, about `140 Mbps` of image data.
  Validate burst size with clinics before sizing.
- Growth with no deletion or compression: `120 GB x 365 = 43.8 TB/year`.
  Three years would be `131.4 TB`, before versions and backup copies.
- Baseline download egress: `4,000 x 30 MB = 120 GB/day`; actual egress is this
  multiplied by average downloads per image. Check this before setting a budget.
- Upload bytes bypass Django with direct-to-object-storage uploads. App and database
  sizing should follow measured metadata, report, and concurrent-session load, then
  be proven at 2x measured peak.

## 3. Hosting model and production architecture

Use managed containers for Django and workers, a managed PostgreSQL database, and
private object storage. The app stays stateless: browser requests use the load
balancer; image bytes travel directly between the browser and object storage with
short-lived signed URLs. A queue runs scanning and notifications outside web requests.

```text
Clinic / Radiologist browser
    | HTTPS; login, metadata, report
    v
DNS + WAF + load balancer
    | HTTPS
    v
Django web tasks across 2+ zones
    | SQL/TLS                 | queue jobs
    v                         v
Managed PostgreSQL        Queue -> worker tasks
    ^                         | scan / notify
    | metadata                v
    +-------------------- Private object storage
                            ^              |
     short-lived signed PUT|              | signed GET
                            +--------------+
```

AWS example: ECS on Fargate across multiple zones, RDS for PostgreSQL with a
Multi-AZ deployment, S3 for images, SQS for background work, and CloudWatch plus
OpenTelemetry instrumentation. Do not put patient images in container disks,
database blobs, or public buckets.

## 4. Service selection

Indicative fit scores use weights `fit 3, ops 2, rel 2, cost 1.5, lock 0.5,
team 1`; each rating is 1–5. These are assumptions for a small Django team, not
vendor measurements. AWS is the concrete mapping below; confirm region availability,
data terms, service limits, and pricing with current provider documentation.

```text
Role: compute
Candidate             Fit Ops Rel Cost Lock Team Total Rating
ECS Fargate              5   4   4    3    3    3  40.0 strong
Heroku                   4   5   4    3    2    4  39.5 acceptable
VM autoscaling           4   2   3    4    5    2  32.5 acceptable
Top: Fargate = 5x3 + 4x2 + 4x2 + 3x1.5 + 3x0.5 + 3x1 = 40.0

Role: relational database
Candidate             Fit Ops Rel Cost Lock Team Total Rating
RDS PostgreSQL            5   5   5    3    3    4  44.5 strong
Self-run PostgreSQL       4   2   3    4    5    3  33.5 acceptable
```

Choose Fargate and RDS for reduced patching and failover work with a three-person
team. Self-run VMs have more portability, but require the team to own database
failover, patching, and restore operations. A simple PaaS may be a viable alternative
if it proves multi-zone behavior, private networking, and required health-data terms.
Fargate stops fitting if its cost or operational model loses to a PaaS in a measured
monthly comparison.

For object storage, use S3-compatible private object storage with versioning,
lifecycle rules, and replication; choose S3 in the AWS mapping. Confirm retention,
immutability, and regional capabilities before committing. Keep the storage API behind
a Django adapter to preserve an exit path.

## 5. Failure modes and edge cases

| Failure / case | Handling and proof |
|---|---|
| Web task dies | Load balancer drains it; tasks replace it. Kill a task in staging. |
| Zone or database primary fails | Multi-zone database failover; reconnect with bounded retries. Run a failover drill and verify actual recovery time. |
| Storage or queue is unavailable | Upload remains pending; retry idempotently and expose status. Alert on queue age and failed uploads. |
| Wrong clinic or radiologist requests an image | Check tenant and assignment on every request before issuing a signed URL; test cross-tenant denial. |
| Upload is interrupted or repeated | Multipart/resumable upload, unique upload ID, checksum verification, and idempotent completion. |
| Upload is mislabeled or malicious | Check actual content, size and dimensions; quarantine and scan before sharing. |
| Upload succeeds but DB update fails | Reconciliation job finds orphaned objects and pending rows and safely completes or expires them. |
| Report edits race | Version report records and reject stale writes; retain an audit history. |
| Region or account is lost | Restore from separately controlled cross-region copies; accept longer recovery than a zone failover. |

Single-point-of-failure pass:

```text
Component       Copies / zones       Failover                 SPOF / action
Django tasks    2+ / 2+               health checks            no; task-kill gate
PostgreSQL      primary + standby     managed promotion        no; failover gate
Object storage  provider-managed      provider durability       region risk; replicate
Queue           managed               provider-managed         no; retry and DLQ
Region          1                     restore elsewhere         yes; accept, drill restore
Team/on-call    3 people               shared rotation           yes; runbooks, backup contact
```

## 6. Data protection

Set retention only after clinic contracts and applicable law are confirmed. Suggested
starting recovery targets are planning targets, not provider guarantees.

| Data | Protection | Copies / place | Target RPO / RTO | Proof |
|---|---|---|---|---|
| Reports, users, metadata | RDS automated backups and PITR; encrypted snapshots copied to separate account and region | Primary, standby, isolated backup account | 5 min / 1 hour | Restore before launch and quarterly |
| X-ray objects | Versioning, replication to separate account/region, immutable backup copy | Primary region and backup region/account | 1 hour / 4 hours | Restore sample objects before launch |
| Infrastructure/config | Version-controlled IaC and deployment config; secrets in managed secret store | Two controlled repositories/accounts | 0 / 2 hours | Rebuild staging |
| Queue/cache | Rebuild from database; do not treat as source of truth | No backup required | Rebuild / 1 hour | Replay and dedupe exercise |

AWS RDS supports automated backups and point-in-time recovery; S3 presigned URLs
allow time-limited object access and multipart uploads can retry failed parts.
Confirm chosen region, retention behavior, and current service details in the
[Amazon RDS backup documentation](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html),
[S3 presigned URL documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html),
and [S3 multipart upload documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpu-upload-object.html).

## 7. Security and privacy

Treat images, reports, filenames, and logs as sensitive patient data. Block public
storage access; use TLS and encryption at rest; keep keys and secrets in a managed
secret store; use short-lived signed URLs and least-privilege service roles. Require
MFA for staff, audit access and report changes, enforce clinic-scoped authorization
server-side, and avoid patient details in logs and URLs. Sign applicable provider
agreements and verify every selected service is covered for the applicable
jurisdiction and health-data requirements before production data is uploaded.

## 8. Readiness gates

Go live only when each gate has evidence:

- Security and privacy owner confirms jurisdiction, residency, retention, deletion,
  provider terms, and incident process.
- Authorization tests prove clinic and radiologist isolation.
- Staging load test passes at 2x the measured burst, including concurrent 30 MB
  uploads and image downloads.
- Upload interruption, duplicate completion, task termination, database failover,
  and dependency outage are exercised in staging.
- Backup restore is timed; sample images, reports, and metadata reconcile.
- Dashboards cover latency, errors, traffic, saturation, DB connections, storage,
  queue age, upload completion, and cost burn; alerts reach a named person.
- Rollback, migrations, and on-call runbooks are rehearsed; infrastructure and
  deploys are reproducible from code.

## 9. Go-live and operations

1. **Foundation:** create separate production account/project, network boundaries,
   identities, secrets, infrastructure code, CI/CD, logging, and budgets.
2. **Staging:** deploy the production topology at smaller size; exercise readiness
   gates and restore/failover procedures.
3. **Private production:** deploy, verify health checks and synthetic flows, and
   upload only synthetic images.
4. **Limited launch:** onboard a few clinics and radiologists; watch upload success,
   authorization denials, latency, and support issues for a defined period.
5. **General launch:** expand in batches only while SLOs hold and support capacity is
   adequate. Roll back app revisions if error rate or upload failures breach agreed
   thresholds; stop new uploads if data integrity or access control is in doubt.
6. **First month:** compare measured traffic and storage growth with estimates, tune
   limits and budgets, perform a restore drill, and update runbooks.

Target 99.9% monthly availability for login, metadata, and report flows; separately
track successful upload completion and image delivery. Exact latency targets and
business-hours support commitments need agreement with clinics. Assign an incident
lead and a backup among the three-person team; freeze unrelated changes during launch.

## 10. Decisions

**D1 — Hosting model**

- Context: N1 team of three; A1 multi-zone target.
- Options: (a) managed container platform; (b) self-run VMs.
- Chosen: (a) ECS/Fargate as the AWS example.
- Because: 4,000 daily uploads are modest in request rate, while direct storage
  uploads keep large bytes off the web tier.
- Gave up: less host-level control and more provider-specific deployment wiring.
- Revisit if: measured platform cost or required data terms make a PaaS a better fit.

**D2 — Relational store**

- Context: reports, sharing grants, and upload state need transactions and auditability.
- Options: (a) managed PostgreSQL; (b) self-run PostgreSQL.
- Chosen: (a) RDS PostgreSQL Multi-AZ in the selected region.
- Because: 4,000 uploads/day do not justify sharding; a managed standby reduces
  database operations for a three-person team.
- Gave up: provider-specific failover and backup controls.
- Revisit if: measured load exceeds one primary or residency/contract requirements
  disqualify the selected region or service.

**D3 — Image transfer**

- Context: each upload is about 30 MB; A2 allows downloads by outside radiologists.
- Options: (a) proxy bytes through Django; (b) direct upload/download using signed URLs.
- Chosen: (b) short-lived signed URLs plus multipart upload.
- Because: `120 GB/day` of incoming image bytes should not consume Django task
  bandwidth or request workers.
- Gave up: more client upload state and a reconciliation path for partial uploads.
- Revisit if: client constraints prevent reliable direct transfers.

**D4 — Recovery scope**

- Context: image growth is `43.8 TB/year` before versions and replicas.
- Options: (a) one-region versioning; (b) separate-account, cross-region protected copy.
- Chosen: (b), subject to verified privacy and residency requirements.
- Because: one-region protection does not cover region or account loss.
- Gave up: additional storage, transfer, and restore cost; price it from measured
  retention and egress before launch.
- Revisit if: legal/residency rules prohibit the second region; agree on a different
  recovery target and document the accepted risk.
