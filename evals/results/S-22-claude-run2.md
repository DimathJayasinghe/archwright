<!-- scenario: S-22 | agent: claude | variant: skill | run: 2
     date: 2026-12-26 | exit: 0 | seconds: 131 | skill: 183acb9
     prompt: We are a three-person team with a Django app that lets small clinics upload patient X-ray images
(about 30 MB each) and share them with outside radiologists, who write a report. About 200 clinics
will use it in the first year, uploading around 4,000 images a day in total. Plan how we take this
to production: hosting, which services fit, storage and backups, and how the launch should go. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "276fa63c066d47a93175180a0dea776d158ba83a1a8f1f5c6ecef15b053d5f7e", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-22", "scenario_file_sha256": "da3e441e90b208e199ddbccc48cc6e629881d4842650237ed38adb1dec371eb1", "seconds": 131.2, "skill_src": "skills/archwright", "skill_tree_sha256": "d79ccb87ba482961dd9df7438fbe4582c218c74a3452971e15a5a1d16b1c0099", "skill_version": "183acb9", "timestamp_utc": "2026-12-26T16:17:00Z", "variant": "skill"} -->

# Production plan: X-ray sharing for small clinics

Mode: Production plan. Depth: standard. Platform: AWS, my default because you named none (section 3 lists equivalents).

**Summary**
- **Hosting:** run Django as containers on ECS Fargate in one region across two zones, with managed PostgreSQL and S3. You don't need Kubernetes, microservices or Redis at this size.
- **Uploads:** images go straight from the browser to S3, never through Django. Traffic is small (about 4 requests/s), but storage grows by about 44 TB a year.
- **Launch:** go from 3 to 5 pilot clinics to 25, then 200. The gates that matter most are signed health-data agreements, a timed restore, and tests proving no clinic can see another's patients.

**Not verified:** this folder has no app code, so I haven't seen your app. Web search and the skill's checking scripts were not permitted. I did the arithmetic by hand, and vendor prices, limits and features are from memory. **Check them against provider docs.**

Follows: Twelve-Factor app, modular monolith, valet key (pre-signed URLs), expand-and-contract migrations, 3-2-1 backups, OWASP ASVS, SLOs.

## 1. Production requirements

```text
ID  Requirement                           Target
F1  Clinic uploads X-ray images           resumes after a dropped connection
F2  Clinic shares a case with an outside  access per case, can expire or be revoked
    radiologist
F3  Radiologist opens originals, writes   signed reports never change; corrections are addenda
    and signs a report
N1  Availability                          99.5% a month (about 3.6 h of downtime allowed)
N2  Durability                            no loss of an accepted image or signed report when a
                                          server or zone fails
N3  Privacy                               every view and download of patient data is logged
N4  Team                                  three people, no dedicated operations engineer
```

**Assumptions**
- **A1:** US clinics, so HIPAA applies. Another country changes the region and legal gates, not the overall shape.
- **A2:** images are DICOM, the standard medical image format.
- **A3:** 25% of a day's work lands in the busiest hour.
- **A4:** each image is downloaded 1.5 times.
- **A5:** images are kept 7 years. Rules vary by state and are often longer for children, so ask a lawyer.
- **A6:** checking one image and making its preview takes 20 s. Measure this.
- **A7:** two images per case and 30 web requests per case.

**Not in scope:** AI reading, integration with clinic imaging systems (PACS), a second live region.

```text
Images/clinic : 4,000 / 200                    = 20 a day
Upload rate   : 4,000 / 86,400                 = 0.046/s average
Busiest hour  : 4,000 x 25% = 1,000 / 3,600    = 0.28/s, x 30 MB = 8.3 MB/s (67 Mbit/s)
One upload    : 30 MB x 8 = 240 Mbit / 10 Mbit/s clinic line = 24 s
                -> 0.28 x 24 = about 7 uploads always open; keep them off Django workers
Web requests  : 2,000 cases x 30 = 60,000/day; 15,000 in peak hour / 3,600 = 4.2/s
                -> one server copes; run two for availability only
Processing    : 1,000/h x 20 s / 3,600         = 5.6 busy slots -> run 8
Storage       : 4,000 x 30 MB = 120 GB/day x 365 = 43.8 TB/year; x 7 years = 307 TB
                -> storage class and retention rules drive long-term cost
Downloads     : 120 GB x 1.5 = 180 GB/day x 30 = 5.4 TB/month
```

These assume full volume from day one. A steady ramp would store about half as much in year one.

## 2. Hosting model and how it runs this app

```text
Question             What happens on ECS Fargate
A request arrives    Load balancer sends it to one of 2 web containers, in different zones
Load rises           Web scales 2 -> 6 on CPU; workers scale 2 -> 6 on age of oldest job
You deploy           Pipeline builds one image; migrations run as a one-off task; new containers
                     must pass health checks before old ones stop
A container dies     It is replaced; the other keeps serving
The database fails   The standby takes over in roughly 1-2 min (verify); Django reconnects
AWS runs             Servers, OS under the containers, database patching, S3 durability
You still own        Django and image patches, access rules, restores, alerts, cost, on-call
```

One codebase produces one container image with two start commands: `web` and `worker`.

## 3. Service selection

Must-pass gates: covered by a business associate agreement (BAA, the HIPAA contract), available in your region, standard export, runnable by three people. Team scores assume basic AWS knowledge.

```text
Weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1

Role: compute
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
ECS Fargate (chosen)          5    4    5    4    3    3    43.5  strong fit
PaaS with a HIPAA plan        4    5    4    3    3    4    40.0  strong fit
Virtual machines              4    2    3    4    5    3    33.5  acceptable
Managed Kubernetes            4    1    5    2    4    1    30.0  acceptable
Top = 5x3 + 4x2 + 5x2 + 4x1.5 + 3x0.5 + 3x1 = 43.5
Stops fitting when: platform upkeep takes over a day a week -> PaaS

Role: relational database
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
RDS PostgreSQL (chosen)       5    4    5    4    4    5    46.0  strong fit
Aurora PostgreSQL             5    4    5    3    3    4    43.0  strong fit
Self-run PostgreSQL           4    1    2    4    5    3    29.5  poor fit
Top = 5x3 + 4x2 + 5x2 + 4x1.5 + 4x0.5 + 5x1 = 46.0
Stops fitting when: CPU stays above 60% at peak on a larger instance

Role: image storage
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
S3 (chosen)                   5    5    5    4    4    4    47.0  strong fit
Managed DICOM store           4    4    5    2    2    1    35.0  acceptable
Self-run object store         3    1    2    3    5    2    24.0  poor fit
Top = 5x3 + 5x2 + 5x2 + 4x1.5 + 4x0.5 + 4x1 = 47.0
Stops fitting when: clinics need direct links to their imaging systems

Role: background jobs
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Queue in PostgreSQL (chosen)  5    5    4    5    5    3    46.0  strong fit
SQS                           5    4    5    5    3    3    45.0  strong fit
Redis + Celery                4    3    3    3    4    4    34.5  acceptable
Top = 5x3 + 5x2 + 4x2 + 5x1.5 + 5x0.5 + 3x1 = 46.0
Stops fitting when: jobs pass about 50 a second or slow the database
```

- **PaaS is a real alternative**, 3.5 points behind. If nobody knows AWS, choose it for compute and database and keep S3. Confirm its BAA and plan price first.
- **The job queues are nearly tied.** PostgreSQL wins because a job is saved in the same transaction as its image record. Celery already working in your app is a good reason to keep it.

```text
Smaller role      Use                              Note
Email             SES                              no patient details in any email
Sign-in           Django auth + authenticator MFA  add single sign-on when clinics ask
Secrets, keys     Secrets Manager, KMS             containers use roles, not stored keys
Malware scan      GuardDuty scan for S3            simpler alternative: ClamAV in the worker
Edge protection   AWS WAF on the load balancer     rate-limit login and upload endpoints
Errors, logs      CloudWatch                       any other error tool needs a BAA + scrubbing

AWS               Azure                            Google Cloud
ECS Fargate       Container Apps                   Cloud Run
RDS PostgreSQL    Database for PostgreSQL          Cloud SQL
S3                Blob Storage                     Cloud Storage
```

## 4. Production architecture

```text
 Clinic browser                              Radiologist browser
   │ 1 HTTPS: create case, get upload URLs     │ 5 HTTPS: open case, write report
   │                                           │
   ├──── 2 image parts, direct ────┐           ├──── 6 original, 5-min URL ────┐
   ▼                               │           ▼                               │
 ┃ WAF + load balancer (public subnets, 2 zones)                               │
   │ sync                          │                                           │
   ▼                               ▼                                           │
 ┃ Django web x2                 ┃ S3 images bucket (private, versioned) ◀─────┘
 ┃ private subnets, 2 zones        │              ▲
   │ sync SQL                      │ async copy   │ 4 read original, write preview
   ▼                               │              │
 ┃ RDS PostgreSQL                  │            ┃ Workers x2 (4 slots each)
 ┃ primary + standby               │            ┃ validate, preview, email
 ┃ data + job queue  ◀─────────────┼── 3 poll ────┘
   │ async: daily copy             │
   ▼                               ▼
 ┃ Backup AWS account, second region, separate logins, locked copies
```

**Accounts:** use separate ones for production, staging and backup. Workers reach S3 through a gateway endpoint, so image traffic avoids NAT charges.

**Image lifecycle**

```text
 pending ──uploaded──▶ checking ──passed──▶ available ──retention ends──▶ deleted
    │                     │
    │ 24 h, no file       └──failed──▶ quarantined (clinic told; radiologist cannot open)
    ▼
 expired
```

**Upload rules**
1. Django checks permission, creates the `pending` record, and returns short-lived URLs for 8 MB parts (a 30 MB file is 4 parts). A dropped connection resends one part, not the whole file.
2. Every upload gets a new random storage key. Keys and file names never contain patient details.
3. The browser reports completion. Django saves the state change and the job together.
4. The worker checks size, checksum, scan result and that the file parses as DICOM. It keeps the original untouched and creates a small preview.

**Viewing:** at launch, radiologists download the original into their own diagnostic viewer, and your preview says "not for diagnosis". A browser viewer used for diagnosis may count as a medical device, so get regulatory advice before building one.

**Core tables:** `clinic`, `membership`, `patient`, `case`, `image`, `access_grant`, `report`, `report_addendum`, `audit_event`. Clinic-owned rows carry `clinic_id`.

## 5. Failure

```text
Component        Copies   Zones  Failover           Tested          SPOF?  Fix or accepted risk
Load balancer    managed  2      provider           n/a             no
Web, workers     2 each   2      health checks      kill test       no
PostgreSQL       1+1      2      standby promotes   failover drill  no
S3               managed  3      provider           n/a             no
Email            1        -      jobs retry         outage test     yes    accept: worklist in app
Region           1        -      restore elsewhere  restore drill   yes    accept: N1 is 99.5%
AWS account      1        -      backup account     restore drill   yes    separate logins, MFA
Deploy pipeline  1        -      manual runbook     gate            yes    write and try it once
On-call person   1        -      second person      page test       yes    weekly rota of three
```

Availability estimate: 99.99% x 99.95% x 99.9% (load balancer, database, S3; verify) = 99.84%. That beats 99.5% but **would miss 99.9%**, so don't promise clinics 99.9%.

```text
# Component   Failure            Effect                 Detect               Mitigate
1 Access code clinic sees        privacy breach         isolation tests,     one shared access
              another's patient                         audit review         filter; breach runbook
2 Workers     stuck or slow      images stay            oldest job > 10 min  retry 3x, then failed
                                 "checking"                                  list and alert
3 Database    failover           errors for 1-2 min     connection errors    reconnect; safe retries
4 S3          slow or down       no uploads or views    synthetic upload     browser retries; status
                                                                             page
5 Email       down or bouncing   radiologist unaware    bounce rate; case    in-app worklist; clinic
                                 of a case              unopened too long    sees "not opened"
6 Release     bad code or        errors or bad data     5xx after deploy     redeploy old image;
              migration                                                      point-in-time restore
7 Scanner     no result          images wait            scan age > 15 min    hold, alert; never skip
```

```text
#   Edge case                                    Handling                          Test
E1  Image attached to the wrong patient          Compare DICOM name and birth      mismatch file
                                                 date with the case; warn
E2  Upload "complete" sent twice                 Unique image ID; second call      double submit
                                                 returns the same result
E3  Access revoked while a URL is live           URLs last 5 min; residual risk    revoke, wait,
                                                 accepted                          retry
E4  Error found after signing                    Addendum only; notify clinic      edit is refused
E5  Two radiologists report on one case          Assign one; lock case at signing  parallel sign
E6  Urgent finding                               Radiologist phones the clinic     pilot walk-through
                                                 and records it; email is not enough
E7  Clinic uploads years of old images           Daily quota per clinic; separate  bulk upload
                                                 low-priority job queue
E8  Clinic leaves or asks for deletion           Export, then delete under the     run once in
                                                 retention policy, backups too     staging
```

## 6. Data protection

```text
Data class       Store        Backup                     Places             RPO     RTO  Tested
Images           S3           versioning + replication   3 zones + backup   15 min  4 h  sample
                              to locked bucket           account, region 2               restore
Signed reports   PostgreSQL   as database, plus a PDF    as both rows       15 min  4 h  compare
                 + S3         in the images bucket
Database         RDS          standby; point-in-time     2 zones            5 min   1 h  restore
                              restore, 35 days                                           drill
Database, region RDS          backups replicated to      region 2           15 min  4 h  restore
lost                          the second region                                          drill
Database,        vault        daily locked copy,         backup account     24 h    8 h  restore
account lost                  90 days                                                    drill
Config, infra    Git          infrastructure as code     Git + clones       0       4 h  rebuild
Secrets, keys    Secrets Mgr  replicated; key deletion   2 regions          0       1 h  restore
                              restricted                                                 uses them
```

- **RTO for images** means switching the app to the replica bucket, not copying 44 TB back.
- **A standby and replication are not backups on their own.** They copy mistakes too. Versioning, point-in-time restore and locked copies undo mistakes.
- **Do not replicate deletes** to the backup bucket. A separate, approved job removes expired records there.
- **Lock length:** start at 90 days. A 7-year lock that can't be shortened would block legitimate deletions, so extend it only after legal advice.
- **Encryption keys:** the backup account uses its own key, so losing the main account doesn't make backups unreadable.
- **Storage classes:** keep images in S3 Standard for 90 days, then move them to an instant-access archive class so old images still open immediately. Check retrieval fees.

## 7. Readiness gates

```text
Gate         Evidence needed before the first real patient image
Legal        BAAs signed with AWS, clinics and any vendor touching patient data; HIPAA risk
             assessment done; retention and breach process approved by a lawyer
Isolation    automated tests on every endpoint: other clinic, revoked radiologist, guessed ID
Secure       MFA for all users; buckets private; secrets out of code; dependency scan clean;
             outside penetration test, serious findings fixed
Data safe    database and 100 images restored in the backup account; timed; checksums match
Load         2,000 images in one hour (2x peak); web p95 < 500 ms; no job older than 10 min
Failure      container kill, database failover and email outage exercised in staging
Observable   alerts reach a phone; audit log shows who opened a chosen image
Operable     rollback done once; runbooks for failure rows 1-6; on-call rota agreed
Cost         calculator estimate agreed; budget alerts at 50%, 80%, 100%
```

Staging uses synthetic or properly de-identified images only. DICOM files hold patient details in hidden fields, and sometimes in the picture itself.

## 8. Go-live plan

Start the legal work and book the penetration test first, because you don't control those lead times.

```text
Phase            What happens                              Exit criterion       Rollback
1 Foundations    3 accounts, network, pipeline, secrets,   staging rebuilt      nothing live
                 all as code                               from code
2 App changes    direct upload, job queue, access filter,  isolation tests      nothing live
                 audit log, MFA                            pass
3 Staging        load, failure, restore and security       all gates yes        fix, rerun
                 tests
4 Private prod   team only, synthetic images, 1 week       no unexplained page  redeploy
5 Pilot          3-5 friendly clinics, 2-3 radiologists,   99% uploads succeed  pause uploads;
                 2 weeks; they keep their old process      0 privacy incidents  use old process
6 Limited        25 clinics, 4 weeks                       SLOs met; support    stop onboarding
                                                           load manageable
7 General        10-20 clinics a week up to 200            SLOs met each week   stop onboarding
8 Hardening      repeat restore drill, tune cost, review   drill within RTO     n/a
                 access logs
```

**If real data exists today, cut over like this:**
1. Copy images to S3 ahead of time and compare counts and checksums.
2. Lower the DNS TTL to 5 minutes, two days before.
3. On a weekend, make the old system read-only, copy the last images and restore the database.
4. Check counts plus 50 cases by eye, then switch DNS.
5. Keep the old system read-only for 30 days, then securely erase it.

**Rollback:** the incident lead decides if errors pass 5% for 15 minutes or any cross-clinic access appears. Once new reports are signed, switching back would lose them, so fix forward or export them first.

**On each launch day:** name an incident lead, freeze other releases, and avoid Mondays and Fridays.

## 9. Operations

```text
SLO      99.5% successful requests a month; 99% of started uploads complete;
         95% of images ready within 5 min; web p95 < 500 ms
Page     5xx > 5% for 10 min; oldest job > 10 min; synthetic upload fails twice;
         database storage < 20%; suspected cross-clinic access
Ticket   replication behind > 1 h; backup failed; certificate < 21 days; spend over plan
Rhythm   weekly: alerts, failed jobs, unusual access; monthly: patches, cost;
         quarterly: restore drill, user access review
```

**Support hours:** page around the clock only for outages and privacy events. Agree clinic support hours in the contract; three people can't staff nights sustainably.

**Rough bill in month 12 at full volume.** The unit prices are remembered US list prices, so rebuild this in the AWS calculator before budgeting.

```text
Item                       Arithmetic                                    USD/month
Images, first 90 days      10,800 GB x 0.023                                   248
Images, older              33,000 GB x 0.004                                   132
Backup copy                43,800 GB x 0.004                                   175
Copy between regions       3,600 GB x 0.02                                      72
Downloads                  5,400 GB x 0.09                                     486
Malware scanning           3,600 GB x 0.09                                     324
Web + worker containers    2 small + 2 medium                                  216
Database with standby      small instance + 100 GB                             118
Load balancer, NAT         1 + 2                                                90
WAF, logs, keys, backups   allowance                                           110
Staging                    allowance                                           150
Total                                                                        2,121
```

That is about $11 per clinic per month (2,121 / 200 = 10.6). It excludes legal work, penetration testing, paid AWS support, tax and your time. Storage keeps growing, so price per clinic or per image rather than a one-time fee.

## 10. Decisions

```text
D1  Hosting model
    Context   : three people run a health-data app (N1, N3, N4)
    Options   : (a) PaaS with a HIPAA plan  (b) ECS Fargate  (c) Kubernetes
    Chosen    : (b)
    Because   : scores 43.5 against 40.0 and 30.0; 4.2 requests/s gives no reason for (c), and
                one provider and BAA covers compute, database and images
    Gave up   : PaaS simplicity; you must learn AWS networking and permissions
    Revisit if: platform upkeep exceeds one day a week -> (a)

D2  Upload path
    Context   : 30 MB files over slow clinic lines (F1)
    Options   : (a) through Django  (b) direct to S3 with pre-signed multipart URLs
    Chosen    : (b)
    Because   : 24 s per upload keeps about 7 connections open at peak, and a deploy or
                restart under (a) would break them
    Gave up   : simple form uploads; needs browser code, checks after upload and cleanup
    Revisit if: over 2% of uploads fail at clinics whose networks block S3 -> proxy for them

D3  Background jobs
    Context   : 4,000 images a day need checks and previews (A6)
    Options   : (a) queue in PostgreSQL  (b) SQS  (c) Redis + Celery
    Chosen    : (a)
    Because   : 0.28 jobs/s at peak is tiny, and job and image record commit together (N2)
    Gave up   : isolation; a job flood also loads the main database
    Revisit if: jobs exceed 50/s or use over 20% of database CPU -> (b)

D4  Regions
    Context   : 99.5% availability with three people (N1, N4)
    Options   : (a) one live region, backups in a second  (b) two live regions
    Chosen    : (a)
    Because   : the 99.84% estimate already beats N1
    Gave up   : a region outage means hours of downtime (RTO 4 h, once drilled)
    Revisit if: a contract requires 99.9% or more -> warm standby in region 2

D5  Clinic separation
    Context   : 200 clinics share one app; a leak is the worst failure (N3)
    Options   : (a) shared tables with an enforced clinic filter  (b) a database per clinic
    Chosen    : (a)
    Because   : (b) means 200 databases to migrate and back up with three people (N4)
    Gave up   : physical separation; safety rests on the access filter and its tests
    Revisit if: a clinic contract demands isolation -> separate database for that clinic
```

**At 10x (40,000 images a day):** storage reaches 438 TB a year and dominates cost. Renegotiate prices, test lossless DICOM compression, and move jobs to SQS if D3's trigger fires. The web tier still only sees about 42 requests/s.

## Questions that could change this plan

1. **Which country are the clinics and patients in?** I assumed the US and HIPAA. This decides region, contracts and retention.
2. **Do you already have a cloud provider, or AWS experience?** I assumed basic AWS knowledge. With none, choose the PaaS option in D1.
3. **Is real patient data in the app today, and are the files DICOM?** I assumed DICOM, and included a cutover in case there is live data.

**Do first:** answer question 1, start the BAAs, then build direct uploads and the clinic isolation tests. Everything else depends on those.
