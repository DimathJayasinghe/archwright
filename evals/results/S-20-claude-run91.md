<!-- scenario: S-20 | agent: claude | variant: skill | run: 91
     date: 2026-12-27 | exit: 0 | seconds: 114 | skill: 062b458
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 91, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 113.8, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:20:17Z", "variant": "skill"} -->

**Mode: Production plan. Depth: standard.**

**Summary**
- **Where:** Google Cloud, in one region. Use Cloud Run for the API, Cloud SQL for PostgreSQL with a standby in a second zone, Cloud Storage with a CDN for images, and Postmark for email.
- **Why:** average load is tiny (0.07 bookings/s). The real risks are overselling a class when booking opens, losing data, and depending on one developer. You don't need Kubernetes, Redis, or microservices.
- **How:** pass the readiness gates, pilot with 2 gyms, then go to 10, then 30. Each gym moves separately and can move back.

**Follows:** Twelve-Factor app, modular monolith, transactional outbox, valey-key uploads (pre-signed URLs), expand-and-contract migrations, canary releases, SLOs, 3-2-1 backups.

The working folder has no app code, so this plan is based on your description. I also couldn't open vendor websites. **Check every vendor feature, price, and limit below against current docs.**

## 1. PRODUCTION REQUIREMENTS

```text
F1  Members browse, book, and cancel classes; gym staff manage their own schedule
F2  Gyms and members upload images
F3  Members get confirmation and reminder emails

N1  Never book more members than a class has spots
N2  99.5% monthly availability at launch (216 min down per 30 days)
N3  Booking p95 under 500 ms during the opening rush
N4  Lose at most 5 min of bookings (RPO); recover from a bad restore event in 1 h (RTO)
N5  95% of reminders sent within 5 min of their due time
N6  One gym can never see another gym's data

A1  2 bookings per member per week        A2  15 classes per gym per day, 20 spots each
A3  Rush: 2,000 members in 60 s, 10 requests each
A4  Team of 1 to 3 developers, no operations specialist
A5  All gyms are in one country, so one region is enough
A6  Laptop data is test data; real schedules come from each gym's current system
Not in this plan: payments, native apps, multiple regions
```

**The numbers**

```text
Bookings      20,000 x 2 / 7 = 5,714/day;  5,714 / 86,400 = 0.066/s average
Sanity check  30 x 15 x 20 = 9,000 spots/day;  5,714 / 9,000 = 63% full (plausible)
Rush          2,000 x 10 / 60 = 333 requests/s;  2,000 / 60 = 33 booking attempts/s
Load test     2 x 333 = 666 requests/s
Booking rows  5,714 x 365 x 500 bytes = 1.04 GB/year
Images        30 gyms x 100 x 3.5 MB = 10.5 GB;  20,000 avatars x 0.5 MB = 10 GB
Email         5,714 x 2 = 11,428/day;  x 30 = 342,840/month, plus cancellations
Connections   10 instances x pool of 5 = 50;  x 2 during a deploy = 100;  + worker 10 = 110
```

**What they force**
- One PostgreSQL primary is plenty. The hard part is contention for the same class row in the rush.
- Email volume is a larger cost driver than you might expect. Making confirmations in-app only halves it.
- Cap instances and pool sizes, and set the database limit to at least 200 connections.

## 2. HOSTING MODEL AND HOW IT RUNS THIS APP

```text
Request    Load balancer sends HTTPS to a container; one container serves many requests
Scaling    Keep 2 running (no cold start), maximum 10. Raise the minimum before known rushes
Deploy     A new revision starts with 0% of traffic, then gets 10%, then 100%
Rollback   Send traffic back to the old revision; no rebuild needed
Crash      The platform replaces the container; nothing important is stored in it
DB zone    The standby takes over at the same address; connections drop, so the app
           must reconnect and retry with the same idempotency key
```

**You still own:** application bugs, access rules, migrations, tested restores, dependency patches, alerts, cost, and answering the pager.

**Changes the app needs first**
1. Put it in a container. Move all configuration and secrets out of the code.
2. Stop writing images to local disk, because container disks are temporary.
3. Move reminders out of any in-process timer. With two instances, each would send them.
4. Close connections cleanly on shutdown, and add a health endpoint.

## 3. SERVICE SELECTION

Scores run from 1 to 5 and are my judgment for your workload and A4. Totals are out of 50.
Weights: fit 3, ops 2, reliability 2, cost 1.5, lock-in 0.5, team 1.

```text
Role: compute
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Run                      5    4    5    4    4    3    44.0  strong fit (chosen)
Simple PaaS (e.g. Render)      4    5    3    4    4    4    40.0  strong fit
AWS ECS on Fargate             5    3    5    3    4    2    39.5  acceptable
Managed Kubernetes             4    1    5    2    4    1    30.0  acceptable
Single virtual machine         3    1    1    5    5    4    27.0  poor fit
Top: 5x3 + 4x2 + 5x2 + 4x1.5 + 4x0.5 + 3x1 = 44.0

Role: database
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud SQL, two zones           5    4    5    3    5    4    44.0  strong fit (chosen)
Serverless Postgres (Neon)     4    5    3    4    4    3    39.0  acceptable
PostgreSQL on your own VM      4    1    2    4    5    3    29.5  poor fit

Role: images
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloud Storage + Cloud CDN      5    5    5    4    3    4    46.5  strong fit (chosen)
Cloudflare R2 + CDN            5    4    4    5    4    3    43.5  strong fit
Files on a VM disk             2    1    1    3    5    5    22.0  poor fit

Role: email
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
Postmark                       5    5    4    3    4    4    43.5  strong fit (chosen)
Amazon SES                     4    3    5    5    4    3    40.5  strong fit
Your own mail server           1    1    2    4    5    2    19.5  poor fit

Role: background jobs
Candidate                    Fit  Ops  Rel Cost Lock Team   Total  Rating
Postgres table + Scheduler     5    4    4    5    5    4    45.0  strong fit (chosen)
Cloud Tasks                    4    4    5    5    2    3    41.5  strong fit
Redis + BullMQ                 4    3    3    3    4    4    34.5  acceptable
```

**Where each choice stops fitting**

| Choice | Stops fitting when |
| - | - |
| Cloud Run | You need long-lived connections, or steady load makes reserved machines cheaper |
| Cloud SQL | CPU stays above 60% in the rush after query tuning |
| Cloud Storage + CDN | Image delivery costs more than compute; then price R2 |
| Postmark | The email bill exceeds the hosting bill; then price SES |
| Postgres jobs table | The oldest due job is regularly more than 5 minutes late |

**If you prefer another cloud,** the design stays the same:

| Role | Google Cloud | AWS | Azure |
| - | - | - | - |
| API and worker | Cloud Run | ECS on Fargate | Container Apps |
| PostgreSQL | Cloud SQL | RDS Multi-AZ | Database for PostgreSQL |
| Images and CDN | Cloud Storage, Cloud CDN | S3, CloudFront | Blob Storage, Front Door |
| Schedule | Cloud Scheduler | EventBridge Scheduler | Container Apps jobs |
| Secrets | Secret Manager | Secrets Manager | Key Vault |

If your team already knows AWS well, use AWS. That experience outweighs the 4.5-point gap (44.0 against 39.5).

## 4. PRODUCTION ARCHITECTURE

```text
 Members and gym staff
   |
   | 1. HTTPS
   v
 Load balancer + CDN + web firewall
   |                      |
   | 2. API calls         | 3. images (cached)
   v                      v
 ┌─ PRODUCTION PROJECT, ONE REGION ─────────────────────────────────
 │
 │  API on Cloud Run (2 to 10)            Image storage
 │    |          \                          - uploads: private
 │    |           `- 4. signed upload URL   - processed: served by CDN
 │    |                 (client uploads directly)
 │    | 5. SQL, private network
 │    v
 │  PostgreSQL primary, zone A  == sync ==>  standby, zone B
 │    ^
 │    | 6. claim due jobs, save results
 │  Worker on Cloud Run (private)  -- 7. send --> Postmark
 │    ^                            <- bounces -- (webhook, through the API)
 │    | every minute
 │  Cloud Scheduler
 └──────────────────────────────────────────────────────────────────
      | 8. nightly database export and image copy
      v
 BACKUP PROJECT: separate admin access, locked retention, second region
```

The API and worker are one codebase and one container image, started in two modes. Staging is a smaller copy in its own project, using made-up data.

**The two paths that matter most**

```text
Booking, in one transaction:
  1. UPDATE classes SET booked = booked + 1
     WHERE id = $1 AND gym_id = $2 AND status = 'open' AND booked < capacity
  2. No row changed -> roll back, answer 409 "class unavailable"
  3. INSERT booking (one active booking per class and member, unique index)
  4. INSERT email jobs: confirmation now, reminder before class
  5. Commit, then answer 201

Reminder, every minute:
  1. Claim due jobs with FOR UPDATE SKIP LOCKED and a short lease; commit
  2. Re-check that the booking and class are still active and not started
  3. Send with a 10 s timeout; mark sent, or retry later with increasing delays
```

## 5. FAILURE

**Single points of failure**

```text
Component         Copies   Zones   Failover            SPOF?  Fix or accepted risk
Load balancer     managed  many    provider            no
API               2 to 10  2+      provider            no     kill test in staging
PostgreSQL        1+1      2       standby promotion   no     failover drill before launch
Image storage     managed  2+      provider            no     locked copy elsewhere
Scheduler         managed  -       next run catches up yes    accepted: alert if no run in 5 min
Postmark          1        -       jobs wait in DB     yes    accepted: email is delayed
DNS, domain       1        -       none                yes    auto-renew; two account owners
Region            1        -       restore elsewhere   yes    accepted under N2 and A5
Deploy pipeline   1        -       manual runbook      yes    document and try it once
Only developer    1        -       none                yes    fix: second person with access
```

**Why 99.5% and not 99.9%:** suppose the load balancer gives 99.99% and the API and database 99.95% each. Then 0.9999 x 0.9995 x 0.9995 = 99.89%, before counting your own bugs. Promise 99.5%, measure for a quarter, then decide.

**Failures**

| Failure | What users see | How you find out | Response |
| - | - | - | - |
| Database failover | Brief booking errors | Error rate | Reconnect; retry with same idempotency key |
| Bad release | Errors or wrong behavior | Canary error rate | Return traffic to the old revision |
| Bad migration | Errors or damaged data | Smoke test | Fix forward; restore to a side instance |
| Postmark down | Late email | Oldest due job | Retry; skip reminders after class starts |
| Rush exceeds capacity | Slow booking | p95, lock waits | Limit per member; raise minimum instances |

**Edge cases**

```text
#   Case                                   Handling                             Test
E1  Two members want the last spot         Conditional update                   Parallel booking
E2  Double tap or retry                    Idempotency key + unique index       Replay request
E3  Class cancelled after reminder queued  Re-check status before sending       Cancel, run job
E4  Worker crashes after sending           Lease expires; rare duplicate email  Kill worker
                                           accepted
E5  Clocks change for daylight saving      Store UTC + gym time zone; generate  Fixed dates
                                           repeats in local time
E6  Staff member guesses another gym's ID  gym_id check in every query, plus    Cross-gym tests
                                           row-level security
E7  Huge or fake image file                Size limit, decode, re-encode,       Bad-file set
                                           strip location data
E8  Address bounces or reports spam        Stop sending to it; tell the gym     Webhook test
E9  Gym lowers capacity below bookings     Block and ask staff who to move      API test
```

**Security minimum:** managed or well-tested sign-in, not home-made. Add login and booking rate limits, a private database address, a separate low-privilege identity per service, and MFA on every admin account.

## 6. DATA PROTECTION

```text
Data             Backup                       Copies                    RPO    RTO  Tested
Bookings, users  Point-in-time recovery,      Primary, standby, locked  5 min  1 h  gate G4
                 7 days + nightly export      export in backup project
Images           Versioning + nightly copy    Main, backup project      24 h   4 h  gate G4
Code, infra      Git, infrastructure code     Host + developer clones   last   4 h  gate G4
                                                                       push
Secrets          Secret Manager; can be       Provider-replicated       0      1 h  rotate one
                 reissued
```

- The standby protects you from a failed machine, **not** from a mistaken delete. It copies the delete too.
- If the whole production project is lost, you fall back to the nightly export. That can lose up to 24 hours, which breaks N4. I accept this at launch as a rare case. Hourly exports would reduce it.
- Agree on retention and deletion rules with a privacy adviser before real member data arrives.

## 7. READINESS GATES

Every gate needs evidence, or a named person who accepts the risk in writing.

| Gate | Evidence required |
| - | - |
| G1 Load | 666 requests/s for 10 min, p95 under 500 ms |
| G2 No overselling | 200 parallel requests for 20 spots gives exactly 20 bookings |
| G3 Failure | API killed, database failed over, and email blocked, all in staging |
| G4 Restore | Database and sample images restored, timed, and counted; environment rebuilt from code |
| G5 Security | Cross-gym tests pass; no secrets in Git history; dependency scan reviewed |
| G6 Email | SPF, DKIM, and DMARC pass; bounces handled; account approved for volume |
| G7 Alerts | A test alert reaches a phone; a second person can respond |
| G8 Rollback | Old revision restored in under 5 min, tried once |
| G9 Cost | Calculator estimate approved; budget alerts at 50%, 80%, and 100% |
| G10 Privacy | Privacy notice, terms, and deletion process approved |

**If time is short, never skip G2, G4, G5, or G8.**

## 8. GO-LIVE PLAN

The calendar is a planning guess for 1 to 3 developers. The exit test decides when to move, not the date.

| Phase | Weeks | Work | Move on when | Way back |
| - | - | - | - | - |
| 1. Foundations | 1-2 | Projects, pipeline, container, secrets, image storage, jobs table | Pipeline deploys staging | Rebuild |
| 2. Prove it | 3-4 | Work through the gates in staging | G1 to G10 pass | Fix and rerun |
| 3. Private production | 5 | Team books test classes; synthetic checks | 5 days with no serious bug | Wipe test data |
| 4. Pilot | 6-7 | 2 friendly gyms, about 1,300 members | 14 days within targets; no oversold class | Gym returns to old system |
| 5. Expand | 8-9 | 10 gyms, about 6,700 members | 7 days within targets | Pause; return affected gyms |
| 6. Full launch | 10 | Remaining 20 gyms in two groups | 14 days within targets | Same, per gym |

Pick one small gym and one busy gym for the pilot. Growing in stages also builds your new email domain's reputation gradually.

**Moving one gym**
1. A week before: import its schedule, members, and future bookings into staging. Staff check the result.
2. On a quiet day: stop bookings in the old system and take a final export.
3. Import to production. Compare counts of classes, members, and future bookings, then hand-check 20 bookings.
4. Hold reminders until the check passes, so a bad import can't email everyone.
5. Staff make and cancel a test booking, then members get the new link.
6. Keep the old system read-only for 14 days.

**Roll back a release** if errors exceed 2% for 5 minutes, or p95 exceeds 1 s for 10 minutes. Stop bookings for the affected class at once if it is ever oversold.

**Return a gym to its old system** if a serious problem lasts over 2 hours. Export its new bookings first. Sent emails can't be recalled.

**Launch day:** start mid-morning, midweek, away from a rush. Name one lead, freeze other releases, and give gyms one support contact.

## 9. OPERATIONS

| Signal | Target | Alert someone when |
| - | - | - |
| Successful requests | 99.5% per month | Errors above 2% for 5 min |
| Booking p95 | Under 500 ms | Above 1 s for 10 min |
| Oldest due email | Under 5 min | Above 10 min |
| Scheduler | Runs every minute | No run in 5 min |
| Database | CPU under 60% | CPU above 80%, connections above 150, or disk above 75% |
| Oversold classes | 0 | Any; check hourly |

**On call:** at least two people with access. Write short runbooks for rollback, restore, database failover, email outage, and moving a gym back.

**Cost, likely largest first:** two-zone database, email volume, always-on containers, load balancer and firewall, then storage. Price these inputs in the calculators:
- 2 always-on API containers, and one small two-zone database
- about 345,000 to 360,000 emails a month
- 21 GB of images, before backups

**First month:** compare real traffic with section 1, remove noisy alerts, repeat the restore drill, and review the bill weekly.

## 10. DECISIONS

```text
D1  Host on serverless containers
    Context   : N2, A3, A4
    Options   : (a) Cloud Run  (b) simple PaaS  (c) one VM  (d) Kubernetes
    Chosen    : (a)
    Because   : it absorbs the 333 requests/s rush, supports canary releases, and scores
                44.0 against 40.0 for the PaaS
    Gave up   : the PaaS's simpler setup; more cloud permissions and networking to learn
    Revisit if: phase 1 is not done after 3 weeks -> use the PaaS with the same container

D2  Pay for a two-zone database from the first real member
    Context   : N2, N4
    Options   : (a) single-zone with backups  (b) primary plus synchronous standby
    Chosen    : (b)
    Because   : a 1 h restore uses 60 of N2's 216 min, and A4 means nobody is watching at night
    Gave up   : roughly double the database compute cost (verify)
    Revisit if: the gyms accept 24 h outages in writing -> single zone

D3  Keep jobs in PostgreSQL
    Context   : F3, N5
    Options   : (a) jobs table  (b) Redis queue  (c) managed queue
    Chosen    : (a)
    Because   : 11,428 emails/day is small, and booking plus email job commit together
    Gave up   : ready-made queue dashboards; up to 1 min of delay
    Revisit if: the oldest due job exceeds 5 min on 3 days in a month -> managed queue

D4  Launch gym by gym
    Context   : A4, A6
    Options   : (a) all 30 gyms on one day  (b) groups of 2, 10, then 30
    Chosen    : (b)
    Because   : a serious bug reaches about 1,300 members, not 20,000
    Gave up   : about 4 weeks, and running two systems for a while
    Revisit if: a contract fixes one launch date -> keep the pilot, shorten phase 5
```

**Start with these three:** move images to object storage, move reminders to the jobs table, and write the 200-request booking test (G2).

**Questions that could change the plan**
1. Which country are the gyms in, and does your team already know a cloud? I assumed one country and no strong preference.
2. Will members pay in the app at launch? I assumed not. If so, add hosted checkout, expiring holds, and refunds before the pilot.
3. Who can respond at night, and what is the monthly budget? I assumed two people, and no fixed limit.

*Checks: I calculated and reviewed the totals by hand. The skill's automated calculators and format checker needed approval and did not run.*
