<!-- scenario: S-20 | agent: claude | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 99 | skill: 062b458
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 99.2, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "062b458", "timestamp_utc": "2026-12-27T03:13:36Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
# Fitness booking app: production plan

Mode: Production plan. Depth: standard.

- **Host it** on one managed platform (Render is my pick) running the API, a background worker and PostgreSQL. Keep images in Cloudflare R2 and send email through Postmark.
- **Launch in waves:** 2 gyms, then 10, then all 30. The traffic is small. The real risks are overselling a class, losing data, wrong reminders, and relying on one person.
- **Before any gym goes live:** make booking safe under concurrency, move files and jobs off the local machine, and complete one timed database restore.

I haven't seen your code, because this folder has no app in it. I also had no web access, so provider features are from memory: **check every item marked "verify"**. The service scores are my judgment, and I added them up by hand.

Follows: Twelve-Factor App, modular monolith, transactional outbox, idempotent consumers, pre-signed uploads (valet key), expand-and-contract migrations, SLOs, 3-2-1 backups.

## 1. Production requirements

```text
F1  Members browse classes, book and cancel; staff manage their own gym's classes
F2  Gyms and members upload images
F3  Members get a confirmation and a reminder by email
N1  Never book more members than a class holds, and one retry never makes two bookings
N2  99.9% monthly availability = 43,200 min x 0.1% = 43.2 min of downtime allowed
N3  Booking p95 under 500 ms at the busiest moment
N4  Database: lose at most 5 min of data (RPO), restore within 1 h (RTO)
N5  A gym's staff can never see another gym's members

A1  20,000 members make 2 bookings a week each
A2  Worst spike: 500 members arrive in 10 s when classes open, each making 1 booking
    and 5 reads
A3  One API instance handles 200 requests/s (prove this in the load test)
A4  One developer runs it; no platform engineer
A5  All gyms are in one country, so one region is enough
A6  No payments inside the app at launch
```

```text
Bookings      20,000 x 2 / 7 = 5,714/day; 5,714 / 86,400 = 0.07/s     -> tiny average
Spike         500 x (1 + 5) / 10 s = 300 requests/s, 50 of them bookings
              -> the hard part is many people hitting one class, not total volume
API size      300 / (200 x 0.7) = 2.1 -> 3 instances
              one lost: 2 x 200 = 400/s, still above 300/s
Rows          20,000 x 2 x 52 = 2.08M/year x 400 B = 0.83 GB/year     -> one database
Email         5,714 x 2 = 11,428/day x 30 = 342,840/month             -> a real cost line
Images        20,000 x 0.3 MB + 30 x 100 x 2 MB = 12 GB stored
Image traffic 5,714 x 5 views x 0.5 MB = 14.3 GB/day = 429 GB/month   -> use a CDN
Connections   5 API x 10 + 2 workers x 5 = 60 -> within PostgreSQL's default of 100
```

Not needed at this size: Kubernetes, microservices, Redis, read replicas, or a second region.

## 2. Hosting model and how it runs this app

| Event | What happens on a managed platform (PaaS) |
| - | - |
| Request | The platform handles HTTPS and routes to one of 3 API instances |
| Load rises | You raise the instance count. Do it *before* a known opening time, because autoscaling can lag a 10-second spike |
| Deploy | New instances start, pass a health check, then take traffic |
| Instance dies | The platform replaces it while the others keep serving |
| Database dies | The standby takes over. Connections drop briefly, so the app must reconnect |

You still own application bugs, permissions, migrations, tested restores, alerts, and incident response.

**Usual laptop-to-production fixes** (check each in your code):

1. Images on local disk: move them to object storage, because platform disks may not survive a deploy.
2. Reminders on an in-process timer: move them to the worker, or 3 API instances will send 3 reminders.
3. Sessions in memory: move them to PostgreSQL or signed cookies.
4. Secrets in files: move them to the platform's secret settings, and replace any ever committed to git.
5. Class times without a zone: store the UTC time plus the gym's time zone.
6. Manual schema changes: use versioned migrations.
7. Shutdown: handle `SIGTERM` by finishing current requests before exiting.

## 3. Service selection

Scores run from 1 to 5. Weights: fit 3, operations 2, reliability 2, cost 1.5, lock-in 0.5, team 1. The maximum is 50.

```text
Role / candidate                    Fit  Ops  Rel Cost Lock Team   Total
HOSTING
  Render (PaaS)          chosen       5    5    3    4    4    4    43.0
  Cloud Run + Cloud SQL               5    4    4    3    4    3    40.5
  AWS Fargate + RDS                   5    3    5    3    3    2    39.0
  One self-managed VPS                3    1    1    5    5    4    27.0
DATABASE
  Platform's PostgreSQL  chosen       5    5    4    4    5    5    46.5
  Separate PostgreSQL vendor          4    4    4    4    4    3    39.0
  PostgreSQL on your own VM           4    1    2    4    5    3    29.5
IMAGES
  Cloudflare R2 + CDN    chosen       5    5    4    5    4    3    45.5
  AWS S3 + CloudFront                 5    3    5    4    4    3    42.0
  Disk on the platform                2    2    2    4    4    5    27.0
JOB QUEUE
  pg-boss (PostgreSQL)   chosen       5    5    4    5    4    4    46.5
  AWS SQS                             4    4    5    5    2    3    41.5
  Redis + BullMQ                      5    3    3    4    4    4    39.0
EMAIL
  Postmark               chosen       5    5    4    3    4    4    43.5
  Amazon SES                          4    3    5    5    4    3    40.5
  Your own mail server                1    1    1    4    5    2    17.5

Hosting: 5x3 + 5x2 + 3x2 + 4x1.5 + 4x0.5 + 4x1 = 43.0
```

| Choice | Stops fitting when |
| - | - |
| Render | A must-have below is missing, or a gym's contract demands controls it lacks |
| Platform PostgreSQL | CPU stays above 70% at peak after query tuning |
| R2 | You need tight integration with another cloud's services |
| pg-boss | The oldest due job waits over 5 minutes, or jobs exceed 100/s |
| Postmark | Its quote for 343,000 emails/month exceeds your budget; then use SES |

**Must-haves to verify before you sign up:** a region near your gyms, a PostgreSQL standby with automatic failover, point-in-time recovery, private networking, and instances spread across zones. If Render fails one, use Cloud Run with Cloud SQL.

## 4. Production architecture

```text
 Members and gym staff
   │ 1 HTTPS                                  │ 2 images: upload by signed URL,
   ▼                                          ▼   view through the CDN
 ┌─ Platform load balancer (HTTPS)          ┌─ Cloudflare R2 + CDN
   │                                          (upload bucket is private)
   ▼
 ┌─ PRODUCTION, one region, private network ──────────────────────────────
 │
 │   API x3 (Node.js) ── 3 booking + job, one transaction ──▶ PostgreSQL
 │                                                            primary
 │   Worker x2 (same code) ── 4 claim due jobs ─────────────▶   │ replicates
 │     │                                                        ▼
 │     │                                                      standby
 └─────┼──────────────────────────────────────────────────────────────────
       │ 5 send email
       ▼
     Postmark ── 6 bounces and complaints (webhook) ──▶ API ──▶ stop emailing address

 Nightly: database dump + image copy ──▶ locked bucket, separate AWS account
 Staging: the same layout, smaller, with made-up data
```

The core of a safe booking:

```sql
BEGIN;
UPDATE classes SET booked = booked + 1
 WHERE id = $1 AND gym_id = $2 AND status = 'open'
   AND starts_at > now() AND booked < capacity;     -- 0 rows: ROLLBACK, return 409
INSERT INTO bookings (class_id, member_id, status)
VALUES ($1, $3, 'active');                          -- unique violation: ROLLBACK, return
                                                    -- the member's existing booking
-- add the confirmation and reminder jobs here, in the same transaction
COMMIT;

CREATE UNIQUE INDEX one_active_booking
    ON bookings (class_id, member_id) WHERE status = 'active';
```

Cancelling must also be one transaction. Mark the booking cancelled only if it is still active, and lower `booked` only if that changed a row.

## 5. Failure

Single point of failure pass:

```text
Component         Copies   Failover            Test             SPOF?  Fix or accepted risk
DNS, balancer     managed  provider            -                no
API               3        health checks       kill one         no     verify zone spread
Worker            2        other takes jobs    kill one         no
PostgreSQL        1+1      standby promotion   failover drill   no     brief dropped requests
Image store       managed  provider            block it         no     booking still works
Email provider    1        jobs wait, retry    block it         yes    accepted: email is late
Platform/region   1        rebuild elsewhere   restore drill    yes    accepted under N2
Developer         1        none                handover drill   yes    train a second person
```

Assuming 99.99% for the balancer and 99.95% for the database, the path is 0.9999 x 0.9995 = 99.94%. That is above N2, but leaves little room for bad deploys. Verify both figures.

| Failure | Effect | Detect | Response |
| - | - | - | - |
| Bad deploy | Errors for everyone | 5xx rate | Roll back to the previous build |
| Bad migration | Data damaged | Errors, row checks | Restore to the minute before |
| Database failover | Bookings fail briefly | Connection errors | Reconnect; safe to retry |
| Worker stops | No reminders | Oldest job age | Restart; skip reminders for started classes |
| Email provider down | Late messages | Send failures | Retry with increasing delays |
| Opening spike | Slow booking | p95, lock waits | Scale up first; limit requests per member |

Edge cases to test:

```text
E1  Two members take the last spot             One succeeds, the other gets "class full"
E2  Member double-taps Book                    Unique index: one booking
E3  Reminder job runs twice                    One record per booking and reminder type;
                                               a crash mid-send can rarely duplicate one
E4  Class cancelled or moved                   Re-check just before sending; tell members
E5  Clocks change                              Repeat classes in gym local time, store UTC
E6  Booked after the reminder time             Skip the reminder; confirmation is enough
E7  Gym lowers capacity below current bookings Block it and show who is affected
E8  Staff change an ID in the URL              Check gym_id on every query; return 404
E9  Huge or fake image                         Limit size, check content, re-encode,
                                               strip location data
E10 Many invites from a new email domain       Send in waves; watch bounces and complaints
```

## 6. Data protection

```text
Data          Backup                              Places               RPO     RTO   Test
Database      Point-in-time recovery + nightly    Primary, standby,    5 min   1 h   Before launch,
              dump to locked bucket               separate account                   then quarterly
Images        Nightly copy                        R2, separate account 24 h    4 h   Restore a sample
Code, config  Git, including platform config      Git host, laptops    0       2 h   Rebuild staging
Secrets       Team password manager               2 people have access 0       1 h   Second person
                                                                                     logs in
```

If the whole platform account is lost, you fall back to the nightly dump, so the RPO becomes 24 hours. A standby is not a backup, since it copies mistakes too.

## 7. Readiness gates

| Gate | Evidence needed |
| - | - |
| Booking is correct | 200 parallel requests for a 20-spot class give exactly 20 bookings |
| Load | 600 requests/s (2x the spike) with booking p95 under 500 ms. Start with 5 instances: 600 / 140 = 4.3 |
| Failure | API kill, database failover, and email outage tested in staging |
| Data | A restore finished within 1 hour, with row counts checked |
| Security | Cross-gym access tests pass, admins use two-factor login, login and reset are rate limited, dependency scan reviewed |
| Email | SPF, DKIM, and DMARC pass; bounce handling works |
| Visibility | A test alert reaches a phone; errors and logs are searchable |
| Operations | Rollback done once; a second person deploys from the runbook |
| Cost | Calculator estimate approved; budget alerts on |
| Privacy | Privacy notice, retention period, and member deletion path agreed. Get local legal advice, especially if you hold health data or members under 18 |

## 8. Go-live plan

Durations assume one full-time developer and a mostly finished app. Exit criteria decide the dates.

| Phase | Work | Move on when | Way back |
| - | - | - | - |
| 1. Foundations, weeks 1–2 | Accounts, CI, secrets, the section 2 fixes, booking transaction | Pipeline deploys to staging | Nothing is live |
| 2. Staging, weeks 3–4 | Load, failure, restore, and security tests | Every gate passes | Nothing is live |
| 3. Private production, week 5 | Your team uses production with a test gym | 5 days with no serious bug | Reset the data |
| 4. Pilot, weeks 6–7 | 2 friendly gyms: one small, one busy | 2 weeks within targets; no oversold class | Gyms return to their old process |
| 5. Wave 2, week 8 | 8 more gyms, 10 in total | 1 week within targets; support is manageable | Pause new gyms |
| 6. Everyone, weeks 9–10 | The last 20 gyms, 10 per week | All live | Pause new gyms |

**Switching over each gym:**

1. A week before, import its members and classes into staging, and have the gym check them.
2. Pick a quiet time and freeze changes in the old system.
3. Import into production, then compare member, class, and future-booking counts.
4. Have gym staff make and cancel a test booking.
5. Turn the gym on with a feature flag, then invite its members in batches.
6. Export bookings daily for the first week, so the gym can fall back to a list.

**Roll back a release** if errors exceed 2% for 5 minutes. **Turn off booking immediately** if any class is oversold. Name one person who makes that call. Sent emails cannot be undone, so keep an off switch for all outgoing email.

## 9. Operations

```text
SLO           99.9% of requests succeed per month; booking p95 under 500 ms
Page someone  5xx above 2% for 5 min; site check fails twice; any class where booked > capacity
Same day      Oldest due job over 5 min; database disk or connections over 70%;
              bounce rate over 2%; backup missing
Deploys       Small and off-peak; add new columns first, remove old ones a release later
Runbooks      Rollback, restore, email outage, database failover, oversold class
```

- **Launch weeks:** no unrelated changes. Check errors, slow queries, job age, and email bounces daily, and run 5 API instances.
- **First month:** replace assumptions A1–A3 with real numbers, repeat the restore drill, then resize.
- **Cost:** get quotes for 3–5 API instances, 2 workers, PostgreSQL with a standby, a small staging copy, 343,000 emails/month, and 12 GB of images with 429 GB/month of traffic. I expect the database and email to be the largest lines. Showing confirmations only in the app would halve email to about 171,000/month.

## 10. Decisions

```text
D1  Hosting
    Context   : one developer runs everything (A4); 300 requests/s peak (A2)
    Options   : (a) managed platform  (b) AWS Fargate + RDS  (c) one VPS
    Chosen    : (a)
    Because   : 3 instances cover A2, and A4 leaves nobody to run servers or cloud networking
    Gave up   : network control and some reliability options; often a higher unit price
    Revisit if: a must-have in section 3 is missing -> Cloud Run + Cloud SQL

D2  Database with a standby from day one
    Context   : N2 allows 43.2 min of downtime a month; N4 allows 1 h to restore
    Options   : (a) single database + backups  (b) primary + standby + backups
    Chosen    : (b)
    Because   : with (a), one 1 h restore uses more than the whole 43.2 min budget
    Gave up   : roughly double the database cost (verify)
    Revisit if: you accept 99.5% (216 min a month) -> (a) is enough

D3  Background jobs in PostgreSQL
    Context   : F3 needs 11,428 emails/day, and none may be lost after a booking commits
    Options   : (a) pg-boss in PostgreSQL  (b) Redis + BullMQ  (c) SQS
    Chosen    : (a)
    Because   : 11,428 / 86,400 = 0.13 jobs/s, and job and booking commit together
    Gave up   : isolation; heavy job load would compete with bookings
    Revisit if: oldest due job waits over 5 min, or jobs exceed 100/s -> SQS with an outbox

D4  Launch in waves
    Context   : 30 gyms, 20,000 members, one developer on support (A4)
    Options   : (a) all gyms on one day  (b) 2, then 10, then 30
    Chosen    : (b)
    Because   : a pilot bug reaches 2 / 30 = 7% of gyms instead of 100%
    Gave up   : about 4 weeks before every gym is live
    Revisit if: a contract fixes one launch date -> pilot earlier, never skip it
```

## Questions for you

1. **Which country are the gyms and members in?** I assumed one. This decides the region and privacy rules, and could rule out Render.
2. **Will members pay in the app at launch?** I assumed not. If so, add a hosted checkout, expiring spot holds, and refund handling, and test them before the pilot.
3. **What are your monthly budget and launch date, and who is the second on-call person?** I assumed no fixed date or budget cap. A tight budget changes D2 first.

**Start with** the booking transaction and its 200-request test, since that can be done on the laptop today. Then confirm the Render must-haves before opening accounts.
