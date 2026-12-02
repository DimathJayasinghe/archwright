<!-- scenario: S-22 | agent: claude | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 409 | skill: 6755f1f
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->

Mode: Production plan. Depth: standard. You didn't name a platform, so this plan uses AWS in depth (assumption A7), with Azure and Google Cloud equivalents in part 4.

SUMMARY
- This app stores a lot of data but serves little traffic. About 120 GB of images arrive each day (about 44 TB in year one), but there are only about 25 web requests per second at peak. Storage, egress and backup copies drive the cost and the design. Django capacity is not a concern.
- Shape: one Django app on serverless containers (ECS Fargate) in two zones, managed Postgres Multi-AZ, and S3 for images. Browsers upload straight to S3 with presigned multipart uploads. A job queue inside Postgres does the processing. Backups go to a locked bucket in a separate account and region.
- The decisions that matter most: images never pass through Django (D2), the compliance check that picks the cloud (D1), and backups that can't be deleted for 44 TB (D5).

Follows: Twelve-Factor app, AWS Well-Architected (reliability, security, cost pillars), the 3-2-1 backup rule with an immutable copy, presigned direct-to-storage uploads, a job queue in the same database (outbox-style), expand-and-contract migrations, SLOs with error budgets, OWASP ASVS for login and access control, and HIPAA Security Rule safeguards (if you're in the US; see Q1).

All numbers are assumptions or computed from them. Check every price, limit and SLA against the provider's docs.

## 1. Production requirements

```text
 ID  Type   Requirement                               Target or measure
 F1  func   clinic uploads an X-ray (about 30 MB)     resumes after a dropped connection
 F2  func   clinic shares a study with a radiologist  per-study grant, revocable
 F3  func   radiologist downloads, writes a report    full-quality original; versioned report
 F4  func   clinic reads the report, is notified      notice within 1 min of signing
 N1  avail  web app and uploads available             99.5% per month (about 3.6 h budget)
 N2  durab  acknowledged images and reports kept      RPO 0 images, 5 min database
 N3  recov  survive region loss or account takeover   RTO 8 h, from the backup account
 N4  secur  patient data protected, access audited    MFA, per-object authz, audit log
 N5  team   three people, no dedicated ops            managed services; daytime on-call
 N6  perf   upload page and worklist feel fast        p95 < 500 ms for page requests
```

Data classes:
- Images: health data, the largest class.
- Reports and patient metadata: health data, small.
- Audit log: security evidence, append-only.
- Account data.

Not in scope for launch: a built-in diagnostic DICOM viewer (radiologists use their own viewer; see Q3), AI reading, billing, PACS or HL7 integration, mobile apps, running in several regions at once.

Assumptions:
- A1: 4,000 images per day across 200 clinics, 30 MB each, uploaded during a 10-hour clinic day.
- A2: the busiest hour has 3x the average hour's uploads (morning backlog).
- A3: each image is downloaded about 2 times (the radiologist, plus a re-open or a clinic view).
- A4: images must be kept at least 7 years (a common medical-record rule; Q1 confirms).
- A5: at peak, about 200 clinic users and about 50 radiologists are active at once.
- A6: clinic upload speeds range from 2 to 20 Mbit/s.
- A7: US clinics under HIPAA. Every vendor that stores patient data must sign a Business Associate Agreement (BAA). In the EU or UK, GDPR rules for health data apply instead. The design still holds, but the region and vendor checks change (Q1).
- A8: this is a new system, so no data moves over from an older one.

Napkin math:

```text
 daily volume : 4,000 x 30 MB                 = 120 GB/day
 year one     : 120 GB x 365                   = about 44 TB (no replicas counted)
                -> storage cost grows every month; lifecycle tiering matters (D4)
 7-year stock : 44 TB x 7 (flat growth)        = about 300 TB; more if clinics grow
                -> an archive tier for old images is required, not optional (D4)
 upload rate  : 4,000 / (10 h x 3,600 s)       = 0.11 images/s avg; x3 = 0.33/s peak (A2)
 ingest bw    : 0.33/s x 30 MB                 = about 10 MB/s = 80 Mbit/s at peak
                -> easy for S3; through Django it would tie up web workers (D2)
 one upload   : 30 MB x 8 bit / 2 Mbit/s       = 120 s on a slow clinic link (A6)
                -> uploads must be resumable and must not hold a web worker (D2)
 egress       : 4,000 x 2 x 30 MB (A3)         = 240 GB/day; x 30 = about 7.2 TB/month
                -> the largest variable cost after storage (verify per-GB price)
 web traffic  : 250 users x 1 req / 10 s       = about 25 req/s at peak (A5)
                -> 2 small containers cover it; the database stays mostly idle
 db rows      : 4,000/day x 365                = about 1.5M studies/year, about 2 GB
                -> the smallest Multi-AZ Postgres class lasts for years
 jobs         : 4,000 x 3 (scan, tags, preview) = 12,000/day / 86,400 s = 0.14/s avg
                -> a queue inside Postgres is enough (D6)
 backup copy  : 120 GB/day x 30                 = about 3.6 TB/month copied cross-region
```

Rough monthly cost at month 12. These are estimates; check them in the AWS pricing calculator.

```text
 S3 primary, about 44 TB, mostly IA tier         about 600-900 USD
 Backup copy, 44 TB, archive tier, other region   about 50-200 USD + about 75 USD transfer
 Egress, 7.2 TB/month                             about 500-650 USD
 Fargate (2 web + 1 worker), ALB, NAT             about 200-300 USD
 RDS Postgres Multi-AZ, small class               about 150-250 USD
 Logs, monitoring, WAF, SES, Secrets Manager      about 100-200 USD
 Total at month 12                                about 1,700-2,600 USD; month 1 about 600
```

## 2. Hosting model and how it runs this app

The app runs on serverless containers (ECS on Fargate) behind an Application Load Balancer (ALB), in one region across two Availability Zones. One Docker image runs three ways:
- `web`: gunicorn serving Django.
- `worker`: the job queue consumer.
- `migrate`: a one-off task in each deploy.

```text
 Request served : ALB -> one of 2 web tasks (one per zone) -> Postgres / S3 API calls.
                  Image bytes never cross this path; browsers talk to S3 directly (D2).
 Scaling        : web 2 -> 4 tasks on CPU > 60% or ALB requests per target; worker 1 -> 3 tasks
                  on queue depth. At 25 req/s peak you will rarely leave the minimum.
 Deploy         : the pipeline builds the image, runs `migrate` as a one-off task, then ECS does a
                  rolling replace behind ALB health checks; a failed health check stops the
                  rollout and keeps the old tasks (deployment circuit breaker, verify setting).
 Task dies      : ECS starts a replacement in about 1 minute; the other zone's task serves
                  meanwhile. Workers pick up the dead task's jobs after a lease timeout.
 Zone dies      : the ALB stops routing to it; RDS fails over to the standby (connections drop for
                  about 1-2 min, verify); Django reconnects on the next request.
 Watch out for  : long-held requests (keep uploads off Django); Fargate tasks have no persistent
                  disk, so no files on local disk; NAT gateway cost and its single copy.
```

What you still own on Fargate:
- Django code and dependency patches, and base-image updates.
- Migrations and autoscaling limits.
- IAM permissions and secrets rotation.
- Backups you have actually restored.
- Cost alerts and being on call.

"Managed" does not mean someone else answers the pager.

Environments: `staging` and `prod` live in separate AWS accounts under one AWS Organization. A third `backup` account only receives copies. Staging runs the same Terraform at a smaller size, with synthetic X-rays (public de-identified sample DICOM files), never real patient data. The same image digest moves from staging to prod; only configuration differs.

## 3. Service selection

Every candidate must pass these checks before scoring:
- It is covered by a signed BAA (A7), or it never touches patient data.
- It offers a region in your jurisdiction.
- Data can be exported in standard formats.
- The three of you can run it.

Dropped at this step:
- Smaller PaaS hosts without a BAA (Render, Fly.io, Railway). Check whether your tier offers one.
- Any error-tracking or email tool that would receive patient data without a BAA.

Weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1. Operations carries a high weight because nobody does ops full-time (N5).

```text
Role: compute (Django web + worker)
Candidate                   Fit Ops Rel Cost Lock Team  Total  Verdict
ECS Fargate + ALB            5   4   4   4    3    3    41.5   chosen: strong fit
Heroku Shield (PaaS + BAA)   4   5   4   2    3    4    38.5   acceptable; costly tier
EC2 VMs + docker compose     4   2   2   5    5    4    34.0   ops burden, weak failover
Top: ECS Fargate = 5x3 + 4x2 + 4x2 + 4x1.5 + 3x0.5 + 3x1 = 41.5
Stops fitting when: you need GPUs or long single jobs (e.g. AI reading); add a batch service.
```

Fargate leads Heroku Shield by 3 points (41.5 against 38.5). If nobody on the team has used AWS, Heroku Shield is a fair choice: it costs more each month but saves about a week of setup.

```text
Role: relational database (users, studies, reports, audit, jobs)
Candidate                   Fit Ops Rel Cost Lock Team  Total  Verdict
RDS PostgreSQL Multi-AZ      5   4   4   4    4    5    44.0   chosen: strong fit
Aurora Serverless v2 (PG)    4   4   5   3    3    4    40.0   more than needed
Self-run Postgres on EC2     5   1   2   5    5    4    35.0   backups, failover on you
Top: RDS PostgreSQL = 5x3 + 4x2 + 4x2 + 4x1.5 + 4x0.5 + 5x1 = 44.0
Stops fitting when: CPU stays over 60% at peak or storage passes about 500 GB; scale the class.
```

```text
Role: object storage (images)
Candidate                   Fit Ops Rel Cost Lock Team  Total  Verdict
Amazon S3 + lifecycle        5   5   5   3    3    4    45.0   chosen: strong fit
Cloudflare R2                4   5   4   5    4    2    41.5   only if BAA gate passes
Self-run MinIO on VMs        4   1   2   4    5    2    28.5   poor fit: 300 TB on disks
Top: Amazon S3 = 5x3 + 5x2 + 5x2 + 3x1.5 + 3x0.5 + 4x1 = 45.0
Stops fitting when: egress passes about half the total bill; then compress (lossless JPEG 2000)
or move hot downloads to a zero-egress store that passes the BAA gate.
```

R2 is 3.5 points behind (45.0 against 41.5) and charges no egress fees (verify). It's worth another look if R2 passes the compliance check.

```text
Role: background jobs (scan, metadata, preview, notifications)
Candidate                   Fit Ops Rel Cost Lock Team  Total  Verdict
Postgres-backed queue        5   5   4   5    5    4    47.0   chosen: strong fit
Celery + Amazon SQS          5   4   5   4    3    3    43.5   strong; one more service
Celery + Redis (ElastiCache) 5   3   3   3    4    4    37.5   Redis is one more SPOF
Top: Postgres-backed queue = 5x3 + 5x2 + 4x2 + 5x1.5 + 5x0.5 + 4x1 = 47.0
Stops fitting when: jobs pass about 50 per second or queue polling shows in database CPU.
```

The Postgres-backed queue can be Procrastinate, or Django's tasks framework with a database backend. Check that it's mature on your Django version before you choose.

Other roles, each with one clear choice (not scored):
- Email: Amazon SES, sending only links and never patient details.
- Secrets: AWS Secrets Manager.
- DNS and TLS: Route 53 and ACM.
- Edge protection: AWS WAF on the ALB.
- Errors: Sentry with PII scrubbing, or its BAA plan (verify).
- Logs and metrics: CloudWatch.
- Malware scan: ClamAV in the worker, or GuardDuty Malware Protection for S3 (verify).

## 4. Production architecture

```text
 Clinic browser / Radiologist browser
   │ 1 HTTPS pages and API calls   (2 image bytes go straight to S3, bottom box)
   ▼
┌ Route 53 + WAF + ALB (TLS) ──────────────────
└──────┬───────────────────────────────────────
 ─ ─ ─ │ ─ VPC, private subnets, AZ a + AZ b ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─
       ▼
┌ Django web, Fargate x2-4 (one per AZ) ───────
│ stateless; 3 signs S3 URLs only after an authorization check + audit
└──────┬───────────────────────────────────────
       │ 4 SQL; study row and job row in one transaction
       ▼
┌ RDS PostgreSQL Multi-AZ ─────────────────────
│ primary AZ a, standby AZ b; 8 daily snapshot copy to the backup account
└──────┬───────────────────────────────────────
       │ 5 claim job (SELECT ... FOR UPDATE SKIP LOCKED)
       ▼
┌ Worker, Fargate x1-3 ────────────────────────
│ 6 scan, read DICOM tags, write preview to S3; 9 email via SES (links only)
└──────────────────────────────────────────────

┌ S3 images bucket (SSE-KMS, versioned, public access blocked) ────────
│ 2 browsers PUT parts and GET images with presigned URLs, 10 min TTL
└──────┬───────────────────────────────────────
       │ 7 replicate (async, cross-region, cross-account)
       ▼
╔ Backup account, other region ════════════════
║ S3 bucket with Object Lock (WORM), archive tier; RDS snapshot copies
╚══════════════════════════════════════════════
```

What each numbered arrow means:
1. Every page and API call.
2. Image bytes go directly between the browser and S3.
3. Django signs upload and download URLs only after checking the user may access that study.
4. Metadata and job rows commit together.
5. Workers claim jobs with `SELECT ... FOR UPDATE SKIP LOCKED`.
6. Workers scan the file, extract DICOM tags and make a preview.
7. S3 replicates images to the backup account.
8. RDS snapshots are copied to the backup account automatically.
9. Notifications go out by email.

S3 and ECR traffic goes through VPC endpoints, not the NAT gateway.

Upload and share flow:

```text
  Clinic        Django        S3            Worker        Radiologist
  │─ new study ▶│             │             │             │
  │◀ part URLs ╌│             │             │             │
  │─ PUT parts, retry each ──▶│             │             │
  │─ complete ─▶│             │             │             │
  │             │─ complete ─▶│             │             │
  │             │             │◀ read + scan│             │
  │             │◀╌ status: ready/rejected ╌│             │
  │─ assign ───▶│             │             │             │
  │             │─ email: new study, no patient data ────▶│
  │             │◀─ open study (MFA session) ─────────────│
  │             │─ authz + audit, signed GET 10 min ─────▶│
  │             │             │◀╌╌ download ╌╌╌╌╌╌╌╌╌╌╌╌╌╌│
  │             │◀─ sign report ──────────────────────────│
  │◀ report mail│             │             │             │
```

When Django completes the upload, it marks the study `uploaded` and inserts the processing job in the same transaction, then answers 202. The worker claims the job and records the result.

Study lifecycle: `uploading -> uploaded -> ready | rejected -> assigned -> reported -> amended`. A report is never overwritten: an amendment is a new version, and the clinic sees both.

Cloud equivalents if you choose another provider (all must pass the same BAA check):

```text
 Role            AWS                     Azure                         Google Cloud
 Compute         ECS Fargate + ALB       Container Apps                Cloud Run
 Postgres        RDS Multi-AZ            Flexible Server, zone HA      Cloud SQL HA
 Objects         S3 + Object Lock        Blob + immutability policy    GCS + bucket lock
 Email           SES                     Communication Services        third-party (SendGrid)
 Secrets         Secrets Manager         Key Vault                     Secret Manager
```

## 5. Failure

Single points of failure:

```text
Component         Copies   Zones  Failover             Tested         SPOF?  Fix or accepted risk
DNS (Route 53)    managed  global provider             n/a            no
ALB + WAF         managed  2      provider             n/a            no
Django web        2-4      2      ECS replaces task    kill test      no
Worker            1-3      2      lease timeout        kill test      no     jobs wait, not lost
RDS Postgres      1+1      2      standby promotion    failover drill no     RPO 0-5 s, RTO 2 min
S3 images         managed  3+     provider             n/a            no
NAT gateway       1        1      none                 no             yes    accepted: only for
                                                                              SES/Sentry; add 2nd
                                                                              if alerts fire
Region            1        -      restore in backup    restore drill  yes    accepted: N1 99.5%,
                                  region (N3, 8 h)                            N3 RTO 8 h
KMS key           managed  region multi-region key     key test       no     key policy denies
                                                                              deletion
Deploy pipeline   1        -      manual runbook       once           yes    documented manual
                                                                              deploy
Email (SES)       1        -      in-app inbox         outage test    yes    accepted: email is
                                                                              a nudge only
Identity (Django) in app   -      same as web          n/a            no     MFA recovery codes
The one AWS admin 1        -      none                 no             yes    two admins + break-
                                                                              glass account
```

Availability of the upload and view path (verify each SLA): DNS 100%, ALB 99.99%, two web copies about 99.99%, RDS Multi-AZ 99.95%, S3 99.9%.

0.9999 x 0.9999 x 0.9995 x 0.999 = about 99.83%

That beats the 99.5% target (N1). S3 is the weakest link, and it can't be improved cheaply.

Failure table:

```text
Failure                   Detect                  Effect              Handling
Upload drops mid-file     part PUT error          upload pauses       retry the part; resume
                          in browser                                  by upload id
RDS failover              RDS event, 5xx spike    1-2 min of errors   retry idempotent reads;
                                                                      status banner
Worker dies mid-job       job lease expires       study waits longer  job re-runs; each step
                                                                      is idempotent
Malware or not an image   scan or DICOM parse     study rejected      clinic told why; object
                          fails                                       quarantined
Bad deploy                health checks, SLO      5xx rate up         circuit breaker; redeploy
                                                                      last good digest
Bad migration             deploy step fails       writes fail         expand-contract; PITR
                                                                      to a new instance
Stolen key, ransomware    GuardDuty, CloudTrail   data deleted or     restore from the backup
                                                  encrypted           account (Object Lock)
Egress or storage spike   AWS Budgets alert       bill grows          per-clinic usage report;
                                                                      upload rate limits
SES suspended (bounces)   SES reputation alarm    no emails           in-app inbox still
                                                                      works; clean the list
```

Edge cases (top ten, ranked by likelihood times impact):

```text
#    Edge case                           Handling                          Test
E1   2 Mbit/s upload drops at 90%        8 MB parts, retry per part,       throttled-network
                                         resume by upload id; abort        browser test
                                         incomplete uploads after 7 days
E2   Same image uploaded twice           SHA-256 per part and object;      upload twice in
     (double click, retry)               dedupe warning per clinic;        e2e test
                                         idempotent complete
E3   Image put on the wrong patient      correction flow with reason and   correction test;
                                         audit entry; assigned             audit assertion
                                         radiologist notified
E4   Two radiologists claim one study    conditional update: claim only    parallel claim
                                         where assignee is null            test
E5   Radiologist removed, holds a link   signed URLs live 10 min; every    revoke, then
                                         new URL re-checks the grant       fetch test
E6   User edits study id in the URL      every query scoped by clinic or   authz matrix
     to another clinic's study           assignment; UUIDs, not integers   per endpoint
E7   Report amended after it was read    new version, never overwrite;     amend test
                                         clinic notified; both kept
E8   Not a radiograph: JPEG named        check DICOM magic bytes and       fuzzed-file
     .dcm, zip bomb, 2 GB file           tags; max 200 MB per object in    test
                                         the signed upload policy
E9   One clinic uploads a 3,000-image    per-clinic upload concurrency     load test with
     backlog on day one                  cap; jobs fair by clinic          one heavy tenant
E10  Deletion request vs required        legal retention (A4) wins;        privacy policy
     retention and locked backups        delete when retention ends;       review
                                         lock period = retention period
```

More edge cases to handle:
- Turnaround clocks across time zones: store times in UTC and show the clinic's zone.
- Patient names and IDs inside DICOM headers and previews: never put them in logs or emails.
- A user's email address changes after a bounce.
- A clinic closes its account: export its data, then keep it for the retention period.
- Patient text burned into images that are shared outside the clinic.

## 6. Data protection

```text
Data class        Store              Backup                     Places              RPO    RTO
Images            S3, versioned      replication to backup      2 regions,          0*     8 h
                  + lifecycle        account, Object Lock       2 accounts
                                     compliance mode, 7 yr
Reports, studies, RDS Postgres       automated + PITR 35 days;  primary, standby,   5 min  1 h
users, audit                         daily snapshot copy to     backup account
                                     backup account, 35 days;
                                     monthly logical dump, 7 yr
Job queue rows    RDS (same)         same as above              same                5 min  1 h
Config, infra     Git + Terraform    remote + local clones      2 remotes           0      4 h
Secrets, KMS keys Secrets Manager,   multi-region key; key      2 regions           0      1 h
                  KMS                deletion denied by policy
* RPO 0 once S3 returns success; the replica lags seconds to minutes (verify S3 RTC option).
```

None of these backups has been tested yet, which is why "Data safe" is a launch gate. Before launch:
1. Restore RDS to a new instance at a chosen time, and time how long it takes.
2. Restore 100 sampled images from the backup bucket and compare checksums.
3. Rebuild staging from Terraform from scratch.

Rules that apply here:
- 3-2-1: the primary bucket, plus a backup bucket in another region and a separate account. In compliance mode, even that account's own admins can't shorten the lock.
- Lifecycle on the primary bucket: Standard for 30 days while images are being read, then Standard-IA, then Glacier Instant Retrieval after 1 year. The backup bucket goes straight to an archive class. Check minimum-duration charges before you set the rules.
- Try Object Lock compliance mode on a test bucket first. Once it's set on real data, nobody can shorten it.
- Backups use KMS keys from the backup account, so the keys survive losing the main account.

## 7. Readiness gates

```text
Gate               Evidence for this system                                      Owner
Targets agreed     N1-N6 signed off; RPO/RTO table above; peak = A1 x A2          lead
Compliance         BAA signed with AWS (and Sentry, if it sees PHI); risk         lead
                   assessment written; data map; privacy notice (Q1)
Load proven        k6 test: 3x peak (1 upload/s of 30 MB, 75 req/s) for 1 h;     dev 1
                   p95 page < 500 ms; workers keep queue age < 5 min
Failure proven     kill a web task, kill a worker mid-job, force RDS failover,    dev 2
                   block SES; all in staging, results logged
Data safe          the three restores in part 6 done and timed                    dev 2
Secure             MFA enforced for all users; authz test matrix (E6) passes;     dev 3
                   bucket public access blocked; dependency scan clean; external
                   pen test of upload and share flows
Observable         dashboards: request rate, errors, latency, saturation, queue   dev 1
                   age, upload failure rate, egress; alerts reach a phone
Operable           runbooks for each failure-table row; rota named; rollback      dev 3
                   rehearsed once
Cost bounded       calculator estimate saved; AWS Budgets at 50/80/100%;          lead
                   anomaly detection on
```

## 8. Go-live plan

There is no old system to switch over from (A8). Launch means turning on DNS and onboarding clinics in waves. Each wave is a feature flag on the clinic record, so rolling back means pausing onboarding, not tearing anything down.

```text
Phase                 Weeks  Exit criterion                          Rollback
1 Foundations         1-3    Terraform for 3 accounts; CI/CD deploys  n/a (nothing live)
                             staging; secrets, logs, alerts live
2 Staging hardening   4-6    all gates in part 7 green, or risks       fix in staging
                             signed off by name
3 Private production  7      prod live; team + 2 trial radiologists   turn off DNS record;
                             run synthetic studies end to end; a      destroy test data
                             real restore done in prod
4 Pilot               8-11   5 clinics, 3-5 radiologists; error rate  pause pilot clinics
                             < 1%, no data incident, upload success   (flag); export their
                             > 99% after retries, for 3 weeks         reports by hand
5 Waves               12-17  waves of 20, 50, then the rest, a week   stop the next wave;
                             apart; each wave meets pilot criteria    existing clinics stay
6 Hardening           18-21  game day; restore drill; cost tuning;    n/a
                             napkin math updated with real numbers
```

Steps to go live in phase 3:
1. Issue the ACM certificates, confirm they validate, and set a renewal alarm.
2. Create the DNS record with a 300 s TTL. Raise it to 1 day once phase 4 is stable.
3. Load reference data (clinics, users, radiologist roster) and check the counts against the source list.
4. Run a synthetic end-to-end check every 5 minutes from outside AWS. It uploads a sample image, assigns it, fetches a signed URL and posts a report.

Some steps can't be undone, so each one waits for a condition:
- Emails to clinics go out only after phase 3 passes.
- Object Lock retention is tried on test buckets in phase 1 before it's set on prod.
- Real patient images are uploaded only after pilot clinics sign the agreements.

Roll back when the error rate is over 2% for 10 minutes, or when any data exposure is suspected. The on-call engineer decides and redeploys the last good image digest. For a data exposure, follow the incident runbook: revoke sessions, rotate keys and preserve CloudTrail logs.

## 9. Operations

```text
 SLI                                   SLO                    Alert
 successful page and API requests      99.5% / 30 days        burn rate 2% budget in 1 h
 p95 page latency                      < 500 ms               > 1 s for 15 min
 upload completion (after retries)     99% of started         < 97% over 1 h
 queue age (uploaded -> ready)         95% < 5 min            oldest job > 15 min
 notification sent after report sign   99% < 1 min            SES bounce rate > 2%
 backup replication lag                < 1 h                  replication failures > 0
 security                              -                      GuardDuty high, root login,
                                                              bucket policy change
 cost                                  budget per month       Budgets 80%, anomaly alert
```

On-call covers clinic hours only (for example 07:00–19:00 clinic time), rotating weekly across the three of you. Outside those hours, only synthetic-check and security alerts page; everything else waits until morning. Each week, one person reviews alerts and cost.

Release habits:
- Deploy during working hours, and never on a Friday during the pilot.
- Migrations follow expand-and-contract, so the previous image can still run against the new schema.

First month after general availability:
- Compare real images per day, file sizes and egress with A1–A3, and update part 1.
- Tune the lifecycle rules from real access patterns.
- Run one restore drill and one RDS failover drill.
- Delete alerts that fired without needing action.

## 10. Decisions

```text
D1  Cloud and hosting model
    Context   : patient data needs a BAA (A7); three people, no ops (N5); 120 GB/day of files
    Options   : (a) PaaS with BAA (Heroku Shield)  (b) ECS Fargate on AWS  (c) EC2 VMs
    Chosen    : (b)
    Because   : 41.5 against 38.5 and 34.0 in part 3; one BAA covers compute, database, storage,
                email; no servers to patch (N5)
    Gave up   : about a week of AWS setup (VPC, IAM, Terraform) that a PaaS would skip
    Revisit if: setup slips past week 3 -> switch to Heroku Shield and keep S3 for images

D2  Upload and download path for 30 MB images
    Context   : 80 Mbit/s peak ingest; a single upload can take 120 s on slow links (A6, F1)
    Options   : (a) upload through Django to S3  (b) browser to S3 with presigned multipart URLs
    Chosen    : (b)
    Because   : (a) holds a gunicorn worker per upload for up to 120 s and restarts from zero
                on any drop; (b) resumes per 8 MB part and keeps web tasks at 2
    Gave up   : more browser code (part retry, resume); CORS rules on the bucket; Django sees
                the file only after the fact, so validation happens in the worker (E8)
    Revisit if: never at this scale; add S3 Transfer Acceleration if far clinics upload slowly

D3  Database
    Context   : 1.5M studies a year, about 25 req/s; RPO 5 min (N2)
    Options   : (a) RDS PostgreSQL Multi-AZ  (b) Aurora Serverless v2  (c) self-run on EC2
    Chosen    : (a)
    Because   : 44.0 in part 3; 2 GB a year fits the smallest class; PITR meets N2
    Gave up   : faster failover and storage auto-growth of Aurora
    Revisit if: CPU > 60% at peak or read replicas are needed for reporting

D4  Storage tiering and retention
    Context   : 44 TB a year, 300 TB over 7 years (A4); reads cluster in the first weeks
    Options   : (a) everything in Standard  (b) lifecycle: Standard 30 d, IA, then Glacier IR
    Chosen    : (b)
    Because   : most images are read within days of upload (A3); the colder tiers cost a
                fraction per GB (verify), and the saving grows with 300 TB
    Gave up   : per-GB retrieval fees and minimum-duration charges on old images
    Revisit if: retrieval fees from old images exceed 10% of the storage bill

D5  Backups for images
    Context   : RPO 0, RTO 8 h for region loss or a compromised account (N2, N3)
    Options   : (a) versioning in the same bucket only  (b) cross-region, cross-account
                replication with Object Lock compliance mode
    Chosen    : (b)
    Because   : (a) does not survive a stolen admin key or region loss; 3,600 GB/month
                replicated is a modest transfer cost (verify)
    Gave up   : double storage (in archive tier) and retention you cannot shorten
    Revisit if: retention law changes (Q1) -> adjust the lock period for new objects only

D6  Background jobs
    Context   : 12,000 jobs a day = 0.14/s; jobs must commit with the study row (E2)
    Options   : (a) Postgres-backed queue  (b) Celery + SQS  (c) Celery + Redis
    Chosen    : (a)
    Because   : 47.0 in part 3; no extra service; the job is enqueued in the same transaction
                as the study row, so no lost or orphan jobs
    Gave up   : SQS's managed durability and scale; some queue tooling (Flower etc.)
    Revisit if: jobs > 50/s or queue queries show up in RDS Performance Insights top 5
```

Open questions (the plan uses the default in brackets):
- **Q1:** Which country are you in, and which laws apply: HIPAA, GDPR or local health-records rules? How many years must images be kept? [US, HIPAA, 7 years. The answer sets the region, the BAA requirement and the Object Lock period.]
- **Q2:** Do you already have an AWS account or AWS skills, or is the team more comfortable on a PaaS? [A new AWS setup. If nobody knows AWS, the fallback in D1 is Heroku Shield plus S3.]
- **Q3:** Are the images DICOM files, and do radiologists need a viewer in the browser? [DICOM, downloaded to their own viewer. A browser viewer such as OHIF can be added later, reading from the same bucket.]

I couldn't run the skill's lint and scoring scripts because they need permission in this environment. I checked the score totals, the arithmetic and the line widths by hand instead.
