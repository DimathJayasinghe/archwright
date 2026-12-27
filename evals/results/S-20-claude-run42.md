<!-- scenario: S-20 | agent: claude | variant: skill | run: 42
     date: 2026-12-26 | exit: 0 | seconds: 183 | skill: 6cb5adf
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 42, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 183.2, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:43:26Z", "variant": "skill"} -->

I'm finishing the production plan now. I couldn't save a draft or run the skill's checker because permission wasn't granted, so I checked the arithmetic by hand.

Mode: Production plan. Depth: standard.

- **Host on one managed platform** (Render is my pick): two API instances, one worker, and managed PostgreSQL with a standby. Add Cloudflare R2 for images and Postmark for email.
- **Skip Redis, Kubernetes, and microservices.** I estimate about 1 request/s on average and 167/s in the worst minute. The bigger risks are overbooked classes, one gym seeing another's data, lost data, and one person knowing everything.
- **Launch in waves:** 2 gyms, then 8 more, then the last 20. Each wave must pass before the next starts.

Follows: Twelve-Factor App, modular monolith, pre-signed uploads (valet key), idempotent consumers, SLOs, 3-2-1 backups.

**Do this today:** push the code to a private remote repository and store a database dump off the laptop. Until then, one lost laptop could end the project.

**What this is based on:** there was no application code in the folder, so statements about your app are assumptions. I also couldn't open vendor sites, so check every vendor feature below against its docs. I give no prices.

## 1. PRODUCTION REQUIREMENTS

```text
F1  Members browse classes, book, and cancel
F2  Gym staff manage classes and see only their own members
F3  Members and gyms upload images
F4  Members get an email reminder 24 hours before class

N1  Never more bookings than class capacity, even with retries
N2  99.5% monthly availability: 30 x 24 x 60 x 0.005 = 216 minutes down allowed
N3  Booking p95 under 500 ms at peak
N4  Database: lose at most 5 minutes of data (RPO), restore within 1 hour (RTO)
N5  95% of reminders sent within 15 minutes of their due time
N6  Runnable by one or two developers with no operations specialist

A1  2 bookings per member per week
A2  25% of members open the app daily, making 20 API requests each
A3  Worst minute: all gyms open booking at once; 1,000 members, 10 requests each
A4  2 MB of images viewed per daily user
A5  No card payments in the app at launch
A6  All gyms are in one country or region
A7  No production data yet; some gyms move over from another booking tool
A8  One API instance handles 200 requests/s (a guess; the load test replaces it)

Not in scope: multi-region, native apps, payments, a waitlist
```

```text
Average load     5,000 users x 20 = 100,000/day; 100,000 / 86,400 = 1.16 requests/s
Worst minute     1,000 x 10 = 10,000 requests;   10,000 / 60 = 167 requests/s
Load test at 2x  167 x 2 = 334 requests/s
Bookings         20,000 x 2 = 40,000/week;       40,000 / 7 = 5,714/day
Booking storage  40,000 x 52 x 500 bytes = 1.04 GB/year
Reminder email   5,714 x 30 = 171,420/month
Images stored    20,000 x 0.5 MB + 30 gyms x 50 x 2 MB = 13 GB
Image traffic    5,000 x 2 MB x 30 = 300 GB/month
DB connections   2 API x 10 + 1 worker x 5 = 25; doubled during a deploy = 50
```

What the numbers force:
- One API instance covers the worst minute (167 against 200). The second is there for failures and deploys.
- One PostgreSQL primary is enough, with no sharding, read replica, or cache.
- Image downloads are far larger than image storage, so download pricing matters more.

## 2. HOSTING MODEL AND HOW IT RUNS THIS APP

On a managed platform (PaaS), you push code and the provider builds and runs it.

| Situation | What happens |
| - | - |
| Normal request | Goes through Cloudflare, then the platform's load balancer, to either API instance |
| Booking rush | Both instances are already running; don't rely on autoscaling for a one-minute spike |
| Deploy | New instances start, pass a readiness check, and take traffic; then old ones stop |
| API instance dies | The other one serves while the platform replaces it |
| Database primary dies | The standby takes over; connections drop briefly and the app must reconnect |
| Worker dies | Jobs wait in PostgreSQL; reminders are late, not lost |

You still own app correctness, access rules, migrations, tested restores, dependency updates, alerts, and cost.

**Changes the app probably needs first:**
1. Move uploads off local disk, since two instances don't share one.
2. Read all configuration and secrets from environment variables.
3. Keep sessions in PostgreSQL or signed cookies, not in process memory.
4. Move reminders out of the API process, or two instances may send them twice.
5. Add `/health/live` and `/health/ready`, and finish in-flight work on SIGTERM.
6. Put every schema change in a versioned migration that the previous release can still run against.

## 3. SERVICE SELECTION

The scores are my judgment for this workload and a team with no assumed cloud experience.

```text
Role: compute   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Render (PaaS)                 5    5    4    3    4    4    43.5  strong fit
AWS ECS Fargate               5    3    5    3    3    2    39.0  acceptable
Single VPS                    3    1    1    5    5    3    26.0  poor fit
```
Stops fitting when: a gym contract requires a region or certification Render lacks.

```text
Role: relational database   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Render Postgres + standby     5    5    4    3    5    4    44.0  strong fit
Amazon RDS Multi-AZ           4    4    5    3    5    3    40.0  strong fit
PostgreSQL on a VM            4    1    2    5    5    3    31.0  acceptable
```
Stops fitting when: database CPU stays above 60% at peak on the largest plan you can afford.

```text
Role: image storage   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Cloudflare R2                 5    5    4    5    4    3    45.5  strong fit
S3 + CloudFront               5    4    5    3    4    3    42.5  strong fit
Dropped at the gate: local disk (two API instances cannot share it)
```
Stops fitting when: images must stay in a country R2 cannot guarantee.

```text
Role: background jobs   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
pg-boss (in PostgreSQL)       5    5    4    5    4    5    47.5  strong fit
Amazon SQS                    4    4    5    5    2    2    40.5  strong fit
BullMQ + Redis                4    3    3    4    4    3    35.0  acceptable
```
Stops fitting when: jobs pass 100 per second, or job queries slow down bookings.

```text
Role: email   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1
Candidate                   Fit  Ops  Rel Cost Lock Team   Total  Rating
Postmark                      5    5    4    3    4    4    43.5  strong fit
Amazon SES                    4    3    5    5    4    3    40.5  strong fit
Dropped at the gate: own mail server (needs deliverability skills the team lacks)
```
Stops fitting when: the email bill exceeds the hosting bill. Then move to SES.

Supporting services, not scored: Cloudflare for DNS and edge protection, GitHub Actions for tests, Sentry for errors, an external uptime monitor, and a separate AWS account that only holds backups.

## 4. PRODUCTION ARCHITECTURE

```text
  Members and gym staff
    │ 1. HTTPS                          │ 2. image upload (pre-signed URL)
    │                                   │    and image download (CDN)
    ▼                                   ▼
  ┌─ Cloudflare: DNS, CDN, WAF       ┌─ Cloudflare R2
  │  rate limits                     │  private uploads, public resized images
  └─                                 └─
    │ 3. HTTPS                          ▲
    ▼                                   │ 7. read upload, write resized
  ═ Render, one region, production project ═════════════════════════
  ┌─ API x2 (Node.js)                ┌─ Worker x1 (same codebase)
  │  stateless, modular monolith     │  reminders, image resize
  └─                                 └─
    │ 4. SQL, private network           │ 5. claim jobs    │ 6. send
    ▼                                   ▼                  ▼
  ┌─ PostgreSQL primary: data + job queue               ┌─ Postmark
  │    └─ replication ─> standby, other zone (verify)   │  bounces return to
  └─                                                    │  the API by webhook
    │ 8. nightly encrypted dump, plus image copies      └─
    ▼
  ═ Separate AWS account, separate login ═══════════════════════════
  ┌─ S3 backup buckets
  │  Object Lock on dumps, versioning on images
  └─
```

Staging has the same layout in a separate project, with smaller plans and synthetic data only.

**Booking must be one transaction**, so the database settles the race for the last spot:

```sql
BEGIN;
UPDATE classes SET booked = booked + 1
 WHERE id = $1 AND gym_id = $2 AND booked < capacity AND starts_at > now();
-- 0 rows: ROLLBACK; return the member's existing booking, else 409 (full or closed)
INSERT INTO bookings (class_id, gym_id, member_id, status)
VALUES ($1, $2, $3, 'booked');
-- unique violation: ROLLBACK, return the existing booking
COMMIT;

-- created once, in a migration
CREATE UNIQUE INDEX one_active_booking
    ON bookings (class_id, member_id) WHERE status = 'booked';
```

**Reminders** run as a sweep every 5 minutes. The sweep finds bookings due a reminder and inserts a row keyed on `(booking_id, kind, starts_at)`, so a repeated sweep adds nothing. The worker rechecks the booking just before sending. A crash between sending and recording can still cause a rare duplicate email, which is acceptable.

## 5. FAILURE

```text
Component      Copies   Zones   Failover           Tested          SPOF?  Fix or accepted risk
Cloudflare     managed  many    provider           no              yes    accepted under N2
API            2        verify  health checks      kill test       no
PostgreSQL     1+1      verify  standby promotion  failover drill  no     confirm zones differ
Worker         1        1       platform restart   kill test       yes    accepted: late email
Postmark       1        -       jobs wait, retry   outage test     yes    accepted: late email
R2             managed  verify  provider           no              yes    accepted: booking works
                                                                          without images
Render region  1        -       restore elsewhere  restore drill   yes    accepted: 4 h rebuild,
                                                                          which breaks N2
Developer      1        -       none               handover test   yes    fix: second person with
                                                                          access and runbooks
```

Availability check, using assumed provider figures: 99.99% x 99.95% x 99.95% = 99.89%. That clears 99.5% but misses 99.9%, so don't promise gyms 99.9%.

| Failure | Members see | Detected by | Response |
| - | - | - | - |
| Bad deploy | Errors | Error rate alert | Redeploy the previous build |
| Database failover | Brief booking errors | Failed readiness check | Reconnect; the unique index makes retries safe |
| Postmark slow or down | Late reminders | Oldest job age | Retry with backoff; drop if class starts within 1 hour |
| Reminder sweep stops | No reminders | Missed heartbeat alert | Restart the worker; the next sweep catches up |
| Accidental bulk delete | Missing bookings | Gym report or count check | Restore to a side database; copy rows back |
| Booking rush over plan | Slow booking | p95 latency | Rate limit per member; add an instance |

```text
#    Edge case                             Handling                             Test
E1   Two members take the last spot        Conditional UPDATE                   200 parallel books
E2   Double tap or retry on Book           Unique index; return existing        Repeat the request
E3   Staff member edits an ID in the URL   gym_id check on every query          Cross-gym test suite
E4   Class moved after reminder was sent   starts_at in key; send a new one     Move class in staging
E5   Class cancelled before the reminder   Recheck status before sending        Cancel, then sweep
E6   Clock change shifts a 07:00 class     Store UTC plus gym time zone         Fixed-date unit test
E7   Booked under 24 hours before class    No reminder; confirm on screen       Late-booking test
E8   Capacity lowered below bookings       Reject; staff cancel people first    API test
E9   Huge or fake image, GPS in a photo    Size cap, decode, re-encode, strip   Hostile file set
E10  Address bounces or reports spam       Suppress it; show staff a flag       Webhook replay
```

**Security minimum:**
- **Gym isolation:** cross-gym access tests run on every build.
- **Sign-in:** use a maintained auth library, rate-limit sign-in and password reset, and require MFA for gym staff and every vendor account.
- **Secrets:** keep them in the platform's secret store, and replace any that were ever in the code.
- **Network:** allow no public database access, and block traffic that bypasses Cloudflare.

## 6. DATA PROTECTION

```text
Data                  Method                          Copies kept in         RPO        RTO
Bookings, accounts    Point-in-time recovery          Render                 5 min      1 h
Same, account lost    Nightly dump, Object Lock 35 d  Separate AWS account   24 h       4 h
Images                Worker copies each upload       R2 + AWS (versioned)   1 h        8 h
Code, configuration   Git                             GitHub + laptops       last push  1 h
Secrets               Password manager vault          Vault + Render         on change  1 h
```

- The standby is not a backup, because it copies a mistaken delete immediately.
- The backup credentials can write but not delete. The dump encryption key lives in the vault, not only in Render.
- These recovery times are goals until a timed restore proves them.
- Deleted members remain in locked dumps for up to 35 days. Say so in the privacy notice.

## 7. READINESS GATES

Every gate needs evidence, or a named person who accepts the risk in writing.

| Gate | Passes when |
| - | - |
| Load | 334 requests/s for 10 minutes, with booking p95 under 500 ms |
| Correctness | 200 parallel requests for 10 spots give exactly 10 bookings |
| Isolation | Every endpoint rejects another gym's IDs |
| Failure | API kill, worker kill, database failover, and Postmark outage tried in staging |
| Restore | One point-in-time restore and one AWS dump restore done and timed |
| Rollback | A bad build reverted by someone following the runbook |
| Email | SPF, DKIM, and DMARC pass; bounces suppress the address |
| Observability | A test alert reaches a phone; an error is traceable to its request |
| People | A second person deploys and restores without help |
| Cost | Calculator estimate approved; budget alerts at 50%, 80%, and 100% |
| Legal | Privacy notice, terms, deletion process, and gym data agreement reviewed by a lawyer |
| Vendor | Zones, recovery window, connection limit, and region confirmed in Render's docs |

## 8. GO-LIVE PLAN

Phases end on their exit criteria, not a date. I can't estimate the build phases without seeing the code. The pilot periods are fixed because class schedules usually repeat weekly.

| Phase | Work | Exit | Rollback |
| - | - | - | - |
| 0. Secure | Remote repository, off-laptop dump, second person given access | A fresh clone runs on another machine | None needed |
| 1. Prepare app | The six changes in section 2, booking transaction, isolation tests | Tests pass in CI | Revert the commit |
| 2. Staging | Full stack, monitoring, all drills | All gates in section 7 pass | Rebuild staging |
| 3. Private production | Team and one test gym, for 1 week | Bookings and reminders correct all week | Wipe and redeploy |
| 4. Pilot | 2 friendly gyms, about 1,300 members, for 2 weeks | SLOs met; no overbooking or data leak | Gym returns to its old tool |
| 5. Wave 2 | 8 more gyms, about 6,700 members in total, for 2 weeks | Same, and support load is manageable | Pause new gyms; move affected ones back |
| 6. Wave 3 | Last 20 gyms, about 5 per working day | All 30 live | Same as wave 2 |
| 7. Harden | Restore drill, resize, compare real load with section 1 | Done within 30 days of wave 3 | Not applicable |

**Moving one gym over:**
1. Import its members and schedule into production, hidden from members, and have gym staff check them.
2. Pick a quiet period. Freeze bookings in the old tool and take a final export.
3. Import that export, then compare member, class, and future booking counts.
4. Have staff make one test booking and one cancellation.
5. Switch the gym's booking link and invite its members.
6. Keep the old tool read-only for 2 weeks. To go back, export the new bookings into it and restore the old link.

**Two launch rules:**
- Send invitations gym by gym. A new domain that suddenly sends 20,000 emails is likely to land in spam.
- Stagger the time each gym opens booking, which removes most of the worst-minute spike.

**Stop and roll back** if errors stay above 2% for 10 minutes. Any overbooking or cross-gym data exposure stops the rollout immediately. Sent emails can't be recalled, so keep a switch that pauses all sending.

## 9. OPERATIONS

| Signal | Target | Alert |
| - | - | - |
| Successful requests | 99.5% per month | Phone: over 2% errors for 10 minutes |
| Booking p95 | Under 500 ms | Phone: over 1 s for 10 minutes |
| Reminder delay | 95% within 15 minutes | Phone: oldest job over 30 minutes, or no heartbeat |
| Overbooked classes | 0 | Phone: hourly check finds any |
| Database | CPU under 60%, disk under 70% | Email; phone at 85% disk |
| Email bounces | Under 2% | Email |
| Nightly dump | One every 24 hours | Email if missing |

- **On call:** two named people alternate weeks. If there is only one, tell gyms the real support hours.
- **Launch days:** one person decides on rollback. Ship nothing else, and don't deploy between 16:00 and 20:00.
- **Runbooks before the pilot:** roll back, restore the database, pause email, replace a leaked secret, and handle a data exposure.
- **Main costs to price:** PostgreSQL with standby, 171,420 reminder emails a month, and three app instances. Staging, monitoring, and backups come on top.

## 10. DECISIONS

```text
D1  Hosting model
    Context   : N6, one or two developers; 1.16 requests/s average, 167/s worst minute
    Options   : (a) managed platform (Render)  (b) AWS ECS Fargate + RDS  (c) single VPS
    Chosen    : (a)
    Because   : scores 43.5 against 39.0 and 26.0; 167/s needs no special infrastructure,
                and under N6 the team's time is the scarce resource
    Gave up   : finer network control and AWS's wider choice of regions and services
    Revisit if: a region or certification is missing, or hosting costs twice an equivalent
                AWS estimate -> (b), moving the same app in containers

D2  Database standby
    Context   : N2 allows 216 minutes down a month; a restore takes up to 60 (N4)
    Options   : (a) single instance, restore from backup  (b) primary plus standby
    Chosen    : (b), switched on before the pilot
    Because   : a 60-minute restore plus an assumed 120 minutes to reach a sleeping
                developer uses 180 of the 216 minutes on one incident
    Gave up   : roughly double the database cost (verify)
    Revisit if: gyms accept a 99% target in writing -> (a)

D3  Background jobs in PostgreSQL
    Context   : F4 and image resizing; 5,714 reminders a day
    Options   : (a) pg-boss in the existing database  (b) Redis + BullMQ  (c) Amazon SQS
    Chosen    : (a)
    Because   : 5,714 / 86,400 = 0.07 jobs/s, far too little to justify another service
    Gave up   : isolation; a job bug can load the booking database
    Revisit if: jobs exceed 100 per second or push booking p95 past 500 ms -> (c)

D4  Image storage
    Context   : F3; 13 GB stored but 300 GB downloaded a month
    Options   : (a) Cloudflare R2  (b) S3 + CloudFront
    Chosen    : (a)
    Because   : downloads are 300 / 13 = 23 times storage, so R2's lack of egress fees
                (verify) fits; scores 45.5 against 42.5
    Gave up   : images sit outside the main platform, with another vendor
    Revisit if: egress terms change or a residency rule excludes R2 -> (b)

D5  Launch in waves
    Context   : first production run; 30 gyms, 20,000 members
    Options   : (a) all gyms on one day  (b) waves of 2, 8, and 20 gyms
    Chosen    : (b)
    Because   : 20,000 / 30 = 667 members per gym, so a pilot fault reaches about 1,300
                people instead of 20,000
    Gave up   : 5 weeks from the start of private production to the start of wave 3
    Revisit if: a contract fixes one launch date -> keep the pilot, merge waves 2 and 3
```

**At 10x (300 gyms, 200,000 members):** the worst minute becomes about 1,670 requests/s. Add API instances and a connection pooler first, then cache class schedules. It can stay a single application.

**Three questions that could change the plan:**
1. **Which country are the gyms and members in?** I assumed one region that Render serves. A residency rule could move you to AWS.
2. **Will the app take payments at launch?** I assumed not. If it will, add hosted checkout, expiring holds on spots, and refunds before the pilot.
3. **What monthly budget and on-call cover do you have?** I assumed you can pay for a standby and name a second person. Without both, promise gyms less than 99.5%.
