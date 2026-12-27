<!-- scenario: S-20 | agent: claude | variant: skill | run: 32
     date: 2026-12-26 | exit: 0 | seconds: 187 | skill: 6cb5adf
     prompt: We built a booking app for fitness classes: a Node.js API, PostgreSQL, image uploads, and email
reminders. It runs on one developer's laptop today. We expect about 30 gyms and 20,000 members at
launch. Plan how we take this to production: where to host it, which services fit best, and how
the launch should go. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "64364c0600639aa623cb0f01f630796da32ae285d4cb718847d93cc665009afe", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 32, "scenario": "S-20", "scenario_file_sha256": "c19f1a9d24ff14986a288323675eded33caed8277f6c317398dbee480d126280", "seconds": 186.7, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:37:44Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 1 | names: python3 -->
# Fitness booking app: production plan

Mode: production plan. Depth: standard. Platform: not named, so I chose AWS (D1).

SUMMARY
- **Hosting:** AWS in one region. The API runs on ECS Express Mode, with RDS PostgreSQL Multi-AZ, S3 with CloudFront for images, and SES for email. Reminders run in a small worker that uses a job queue inside PostgreSQL.
- **Main risks:** traffic is small, about 2 requests/s on average. The real risks are overbooked classes, reminder emails landing in spam, and data with no tested restore.
- **Launch:** go live in waves of 2, 10, then 30 gyms. Each wave has an exit test and a way back.

Follows: Twelve-Factor app, modular monolith, transactional outbox, idempotent consumer, pre-signed uploads (valet key), expand-and-contract migrations, canary deploys, 3-2-1 backups, SLOs.

**What this is based on:** the project folder contains no app code, so this plan rests on your description. I checked facts marked [docs] against AWS documentation on 2026-12-26. Other vendor facts and prices are unverified. I did the arithmetic by hand.

## 1. Production requirements

```text
ID  Requirement                                  Target
F1  Browse and book classes, cancel              p95 < 500 ms, including opening spikes
F2  Gyms upload images                           visible within 1 minute
F3  Email reminders before class                 99% sent within 10 min of due time
N1  Availability                                 99.9% a month = 43 min down (30 days)
N2  A class is never overbooked                  0 cases, even under a spike
N3  Confirmed bookings survive a server or       RPO 0 for a zone failure;
    zone failure                                 RPO 5 min for a bad delete
N4  One gym never sees another gym's data        0 cases, covered by automated tests
N5  A very small team can run it                 no servers to patch, no Kubernetes
```

Assumptions (please correct these, because the sizing depends on them):

```text
A1  Each member makes 3 bookings a week
A2  30% of members are active daily, 30 API requests each; peak is 10x average
A3  Worst spike: 1,000 members within 10 s of booking opening, 3 requests each
A4  Two emails per booking (confirmation, reminder), plus 15% for changes
A5  One 1 vCPU API task handles 300 requests/s (unproven; the load test decides)
A6  The team is 1 to 3 developers; no payments at launch; all gyms in one country
A7  6,000 gym images at 3.5 MB (with resized copies); 20,000 profile photos at 0.5 MB
```

Not in scope at launch: multiple regions, microservices, Redis, a search engine.

```text
Bookings   20,000 x 3 / 7            = 8,571 a day; / 86,400 = 0.10/s
API        20,000 x 30% x 30         = 180,000 a day; / 86,400 = 2.1/s; x 10 = 21/s peak
Spike      1,000 x 3 / 10 s          = 300 requests/s   -> this sizes the API
Tasks      300 / (300 x 0.7) = 1.4   -> 2 tasks, + 1 spare = 3
Email      8,571 x 2 x 1.15          = 19,713 a day, about 591,000 a month
DB growth  8,571 x 365 x 400 B       = 1.25 GB a year   -> one database is plenty
Images     6,000 x 3.5 MB + 20,000 x 0.5 MB = 21 + 10 = 31 GB
```

Autoscaling takes minutes and the spike lasts seconds, so all 3 tasks must already be running.

## 2. Hosting model and how it runs this app

The hosting model is serverless containers: you supply a container image and AWS runs it.

| Question | Answer |
| - | - |
| How is a request served? | A load balancer sends HTTPS traffic to one of 3 identical API tasks |
| How does it scale? | On CPU, with a 60% default target [docs]. Set min 3, max 6 (the defaults are 1 and 20) |
| How does a deploy work? | Canary by default [docs]: a small share of traffic goes to the new version first |
| What if a task dies? | It is replaced automatically while the other two serve traffic |
| What if the database zone dies? | The synchronous standby in another zone takes over [docs]. Expect errors for a minute or two (verify in the drill) |
| Where does the reminder worker run? | As a normal ECS service using the same image. Express Mode is aimed at HTTP apps |

**Changes the app probably needs before it can leave the laptop:**

1. Put the code in a private remote repository today. One lost laptop currently loses everything.
2. Build one container image. Read all configuration from the environment, and replace every secret that has lived on the laptop.
3. Move uploads from local disk to S3. Files on a container's disk vanish when it is replaced.
4. Move reminders out of the API process. With 3 tasks, an in-process timer sends each reminder three times.
5. Enforce class capacity inside the database (D4).
6. Add versioned migrations, `/health` and `/ready` endpoints, JSON logs, and clean shutdown on SIGTERM.

You still own the app code, access rules, migrations, tested restores, dependency updates, alerts and cost.

## 3. Service selection

Scores run from 1 to 5 and are my judgment for this workload. The maximum total is 50.

```text
Weights: fit 3, ops 2, reliability 2, cost 1.5, lock-in 0.5, team 1

Role: hosting               Fit  Ops  Rel Cost Lock Team   Total  Rating
ECS Express Mode (chosen)     5    3    5    3    4    3    40.5  strong fit
PaaS such as Render           4    5    3    3    5    4    39.0  acceptable
Managed Kubernetes            3    1    5    2    4    2    28.0  poor fit
One virtual machine           3    1    1    5    5    4    27.0  poor fit

Role: database              Fit  Ops  Rel Cost Lock Team   Total  Rating
RDS PostgreSQL (chosen)       5    4    5    3    5    4    44.0  strong fit
Aurora PostgreSQL             5    4    5    2    3    3    40.5  strong fit
Self-run PostgreSQL           4    1    2    4    5    3    29.5  poor fit

Role: images                Fit  Ops  Rel Cost Lock Team   Total  Rating
S3 + CloudFront (chosen)      5    4    5    4    4    3    44.0  strong fit
Cloudflare R2 + CDN           4    4    4    5    4    3    40.5  strong fit

Role: email                 Fit  Ops  Rel Cost Lock Team   Total  Rating
Amazon SES (chosen)           5    3    4    5    4    3    41.5  strong fit
Postmark                      5    5    4    1    4    4    40.5  strong fit

Role: background jobs       Fit  Ops  Rel Cost Lock Team   Total  Rating
Queue in PostgreSQL (chosen)  5    4    4    5    5    4    45.0  strong fit
SQS + EventBridge             4    4    5    5    3    3    42.0  strong fit
Redis + BullMQ                4    3    3    3    4    4    34.5  acceptable

Example: ECS Express = 5x3 + 3x2 + 5x2 + 3x1.5 + 4x0.5 + 3x1 = 40.5
```

**Two of these are close calls:**
- **Hosting (1.5 points):** I couldn't open Render's docs to confirm its database standby sits in another zone, so I scored its reliability at 3. If nobody on your team knows AWS and you confirm that point, a PaaS is a sound choice. The rest of this plan still applies.
- **Email (1 point):** the cost of about 591,000 emails a month decides it. If you send reminders only, compare again.

AWS App Runner, a common suggestion for this job, is closed to new customers [docs].

```text
Service        Stops fitting when
ECS Express    you need deploy or network settings it does not expose -> standard ECS service
RDS            CPU stays above 60% at peak on the largest size you are willing to pay for
SES            bounce or complaint rates threaten sending, or support is too slow
Job queue      jobs exceed 50/s, or queue queries appear among the slowest in the database
```

**Smaller roles:**
- **Secrets:** Secrets Manager.
- **Logs and alerts:** CloudWatch.
- **Code errors:** Sentry or similar.
- **Uptime:** a checker hosted outside AWS.
- **Deploys:** GitHub Actions with short-lived credentials.
- **Infrastructure code:** Terraform or CDK.

**If you must use another cloud:** the equivalents are Container Apps with Azure Database for PostgreSQL, or Cloud Run with Cloud SQL.

## 4. Production architecture

```text
 Members and gym staff (web or mobile)
   │ 1 HTTPS (sync)                       │ 2 images (sync)
   ▼                                      ▼
 ┌───────────────────────────┐          ┌───────────────────────────┐
 │ Load balancer (public)    │          │ CloudFront CDN            │
 └─────────────┬─────────────┘          └─────────────┬─────────────┘
               │ 3 HTTP (sync)                        │ 4 read on miss
               ▼                                      ▼
 ┌───────────────────────────┐          ┌───────────────────────────┐
 │ API: 3 tasks, 2+ zones    │          │ S3 images (private)       │
 └─────────────┬─────────────┘          └─────────────▲─────────────┘
               │ 5 SQL: booking + job                 │ 7 resize (async)
               ▼                                      │
 ┌───────────────────────────┐  6 claim ┌─────────────┴─────────────┐
 │ RDS PostgreSQL            │◀─────────│ Worker: 1 task            │
 │ primary + standby zone    │   jobs   │ reminders, image resize   │
 └─────────────┬─────────────┘          └─────────────┬─────────────┘
               │ 9 nightly dump (async)               │ 8 send (async)
               ▼                                      ▼
 ┌───────────────────────────┐          ┌───────────────────────────┐
 │ Locked backup bucket      │          │ Amazon SES -> inboxes     │
 │ other account and region  │          │ bounces -> suppress list  │
 └───────────────────────────┘          └───────────────────────────┘
```

- **Uploads:** the API issues a short-lived pre-signed URL and the browser uploads straight to S3. The worker then checks the real file type and pixel size, strips location data, and creates resized copies.
- **Network:** API tasks run in public subnets, the Express Mode default [docs], but accept traffic only from the load balancer. This avoids paying for a NAT gateway. The database has no public address and accepts only the API, worker and backup tasks.
- **Accounts:** use three AWS accounts: production, staging and backup. Require MFA on all of them.
- **Access:** tasks reach S3 and SES through IAM roles, so no AWS keys are stored.
- **Connections:** normal use is 3 x 10 + 5 = 35. The worst case, a deploy at full scale, is 12 x 10 + 2 x 5 = 130. Confirm the database limit is well above that.
- **Security:** check gym and member ownership on every request. Rate-limit login, password reset and booking per account. Keep per-IP limits loose, because everyone on a gym's Wi-Fi shares one address.

## 5. Failure

**Single points of failure**

```text
Component       Copies  Zones  Failover           Tested         SPOF?  Fix or accepted risk
DNS, CDN        managed global provider           n/a            no
Load balancer   managed 2+     provider           n/a            no
API             3       2+     health checks      kill test      no
PostgreSQL      1+1     2      standby promotion  failover drill no
S3 images       managed 3+     provider           restore test   no
Worker          1       1      ECS restarts it    kill test      yes    accepted: reminders
                                                                        run minutes late
Email (SES)     1       -      jobs wait, retry   block SES      yes    accepted: late email
AWS region      1       -      restore elsewhere  restore drill  yes    accepted under N1
Developer       1       -      none               access test    yes    second person with
                                                                        access and runbooks
```

If the parts offer 99.99% (load balancer), 99.9% (each API task, one spare counted) and 99.95% (database), the path is 0.9999 x 0.999999 x 0.9995 = 99.94%. That clears N1 by only about 17 minutes a month, so one bad deploy could use it up. Verify these inputs against the published SLAs.

**Failure modes**

```text
# Component   Failure            Effect                  Detect              Mitigate
1 Database    zone or host loss  errors for minutes      5xx, RDS event      standby; client retries
                                                                             with same key
2 Database    slow query         all pages slow          p95, connections    5 s query timeout,
                                                                             indexes, small pool
3 Deploy      broken release     errors for some users   canary alarm, 5xx   roll back to last image
4 Worker      stopped or stuck   no reminders            no heartbeat 5 min  auto restart; skip once
                                                                             class has started
5 SES         down or paused     no email                oldest job > 10 min retry with backoff; show
                                                                             bookings in the app
6 Images      bad or huge file   worker crash            failed job count    size and pixel limits;
                                                                             3 tries, then park
7 Data        wrong delete       bookings lost           support, row counts point-in-time restore
```

Residual risk: a full region outage means hours offline and up to 24 hours of lost bookings.

**Edge cases**

```text
#   Case                                      Handling                         Test
E1  Two members take the last spot            conditional update (D4)          100 parallel requests
E2  Member double-taps or the app retries     unique class + member; same key  repeat the request
E3  Worker crashes after sending an email     claim with lease; a rare         kill worker mid-batch
                                              duplicate is accepted
E4  Class cancelled after reminder is queued  re-check status before sending   cancel, then run job
E5  Clocks change; 07:00 class must stay put  store UTC plus gym time zone     fixed-date unit test
E6  Staff change a gym ID in the URL          ownership check on every query   cross-gym test suite
E7  Capacity cut below current bookings       reject; staff choose who moves   API test
E8  Many 18:00 classes: 2,400 reminders due   spread over 10 min = 4/s         load test the worker
    at once (30 gyms x 4 classes x 20)
E9  Address bounces or is marked as spam      suppress it; show staff a flag   SES simulator
```

## 6. Data protection

```text
Data           Store       Backup                   Places              RPO    RTO  Tested
Bookings,      RDS         point-in-time, 14 days   primary + standby   5 min  1 h  restore
members                    nightly dump, locked     backup account,     24 h   8 h  drill, both
                           30 days                  second region                   paths
Images         S3          versioning, replication  2 accounts          1 h    4 h  sample
                                                                                    restore
Code, infra    Git         remote + one clone       2 places            0      4 h  rebuild
                                                                                    staging
Secrets        Secrets     recovery copy in a       2 places            0      1 h  rotate one
               Manager     team password vault
```

- RDS uploads transaction logs every 5 minutes, and a restore creates a **new** instance [docs]. The runbook must therefore cover pointing the app at it.
- Set retention to 14 days explicitly. The default through the API or CLI is 1 day, and the maximum is 35 [docs].
- Enable S3 versioning on the backup bucket, because Object Lock requires it [docs].
- Check that data residency rules allow a second region.

## 7. Readiness gates

Every gate needs a yes, or a named person who accepts the risk.

```text
Gate          Evidence required
Load          600 requests/s (2x spike) for 5 min in staging, p95 < 500 ms, 0 overbookings
Failure       API task killed, database failover forced, SES blocked; all recover as planned
Restore       both restore paths done and timed against the 1 h and 8 h targets
Security      cross-gym tests pass; no secrets in Git; dependency scan reviewed; MFA on
Email         SES production access granted; SPF, DKIM, DMARC pass; bounces are suppressed
Alerts        a test page reaches a person's phone; the outside uptime check works
Operable      rollback rehearsed; a second person deploys using only the runbook
Cost          calculator estimate approved; budget alerts at 50%, 80% and 100%
Privacy       privacy notice, deletion process and data map checked for your country
```

**Start the email gate first, because it depends on other people.** New SES accounts can send only 200 emails a day, and only to verified addresses. AWS gives an initial response within 96 hours, and it can take longer if they need more information [docs]. You need about 19,700 a day.

## 8. Go-live plan

```text
Phase             What happens                        Move on when             Way back
0 Secure code     remote repo, new secrets, request   build runs from a        n/a
                  SES access, buy domain              clean machine
1 Foundations     accounts, infra code, pipeline,     staging can be rebuilt   destroy, rebuild
                  staging, app changes (section 2)    from code
2 Prove it        run every gate in section 7         all gates are yes        fix, retest
3 Private prod    team only, fake gym, 1 week         no pages, reminders on   no users affected
                                                      time all week
4 Wave 1          2 gyms, about 1,300 members,        SLOs met; 0 overbooked;  switch gym off,
                  2 weeks                             staff sign off           use roster
5 Wave 2          10 gyms, about 6,700 members,       SLOs met; bounces < 2%;  pause new gyms
                  2 weeks                             DB CPU < 40% at peak
6 All gyms        remaining 20, about 5 every         30 gyms live, one full   pause new gyms
                  few days                            month inside SLO
```

The week counts are observation periods, not build estimates. Phases 1 and 2 depend on how much of section 2 the app already does, which I can't judge without the code.

**Choosing gyms:** for wave 1, pick one quiet gym and one with a real booking rush. If all gyms must start on one date, still run the two-gym pilot first.

**Bringing each gym on:**
1. Import its classes and members from a file into staging, then have the gym check the counts.
2. Agree a switch time outside class hours, and stop bookings in the old system.
3. Import into production, compare counts, and have staff make one test booking.
4. Enable the gym with a per-gym flag, then send invitations in batches. This also builds the new domain's sending reputation gradually.
5. Email staff a daily class roster. If the app fails, the front desk still knows who is booked.

Never take bookings in both systems at once, because that causes overbooking.

**DNS:** create and validate certificates early, and set the record TTL to 300 seconds a day before. The AWS pages I read don't say how custom domains work with Express Mode, so prove this in phase 1. The fallback is a standard ECS service with the same image.

**Launch-day rules:** one named person decides on rollback.
- Roll back the release if errors exceed 2% for 5 minutes.
- Switch bookings off at once for any overbooked class or any cross-gym data leak.
- Sent emails can't be undone, so test each new template on internal addresses first.
- Make no unrelated changes on wave days.

## 9. Operations

```text
SLO         99.9% of requests succeed; booking p95 < 500 ms; 99% of reminders within 10 min
Page now    uptime check fails 3 min | 5xx > 2% for 5 min | no worker heartbeat for 5 min
            any overbooked class | database storage < 15% free
Next day    DB CPU > 60% for 1 h | bounces > 2% | failed jobs > 10 | budget at 80%
Runbooks    roll back, restore, failover, email stopped, switch a gym off, leaked secret
```

**On-call:** one developer can't cover every hour. Name a backup person, and tell gyms your support hours.

**Cost:** my rough guess is $300 to $600 a month including staging. That is from memory, so check it in the AWS calculator before relying on it. The main drivers are API tasks, the two-zone database, email volume, the load balancer and logs.

**First month:** compare real traffic with A1 to A5, tune the task count, repeat the restore drill, and remove noisy alerts.

**At 10x (200,000 members):** the spike becomes about 3,000 requests/s. The likely first bottlenecks are database connections and contention on popular classes. Add a connection pooler and cache the class schedule before considering anything larger.

## 10. Decisions

```text
D1  Where to host
    Context   : small team (N5, A6), modest traffic, 99.9% target (N1)
    Options   : (a) ECS Express Mode on AWS  (b) PaaS such as Render  (c) one virtual machine
    Chosen    : (a)
    Because   : scores 40.5 against 39.0 and 27.0; a standby in another zone is documented
                (N3); images, email and backups share one provider and its access roles
    Gave up   : the simpler setup of a PaaS; more AWS concepts to learn
    Revisit if: phase 1 stalls on AWS setup for over 2 weeks and the PaaS confirms a
                standby in another zone -> choose (b)

D2  Database with a standby
    Context   : bookings must survive a zone failure (N3)
    Options   : (a) single RDS instance  (b) RDS Multi-AZ
    Chosen    : (b)
    Because   : a restore from backup takes about 1 h (section 6), more than the 43 min
                a month that N1 allows; the standby recovers in minutes
    Gave up   : roughly double the database cost; the standby cannot serve reads
    Revisit if: the business accepts 99.5% (3.6 h a month) -> (a)

D3  Reminders through a job queue in PostgreSQL
    Context   : reminders must survive restarts and not repeat (F3)
    Options   : (a) timer inside the API  (b) PostgreSQL queue such as pg-boss + worker  (c) SQS
    Chosen    : (b)
    Because   : 19,713 emails / 86,400 = 0.23/s is tiny; booking and job commit together, so
                neither exists without the other; (a) would send 3 copies from 3 tasks
    Gave up   : job load shares the booking database
    Revisit if: jobs exceed 50/s or slow down booking queries -> (c)

D4  Prevent overbooking in the database
    Context   : N2 under the A3 spike
    Options   : (a) read free spots, then insert  (b) conditional update + unique constraint
    Chosen    : (b)
    Because   : 1,000 members in 10 s = 100 bookings/s; with (a), two requests can read the
                same last spot; (b) makes the check and the change one step
    Gave up   : brief lock waits on very popular classes
    Revisit if: lock wait p95 exceeds 200 ms -> queue bookings per class

D5  Launch in waves
    Context   : 30 gyms, and an app that has never served real users
    Options   : (a) all gyms on one day  (b) waves of 2, 10, then 30
    Chosen    : (b)
    Because   : a serious bug in wave 1 reaches about 1,300 members, not 20,000
    Gave up   : at least 4 weeks of pilot time before the remaining 20 gyms join
    Revisit if: a contract fixes one launch date -> keep the 2-gym pilot, merge later waves
```

The core of D4, run in one transaction:

```sql
BEGIN;
UPDATE classes SET booked = booked + 1
 WHERE id = $1 AND gym_id = $2 AND status = 'open' AND booked < capacity;
-- 0 rows updated: ROLLBACK and return 409 "class full"
INSERT INTO bookings (class_id, member_id) VALUES ($1, $3);  -- UNIQUE (class_id, member_id)
-- duplicate: ROLLBACK and return the existing booking
-- insert the confirmation and reminder jobs here, in the same transaction
COMMIT;
```

If you keep cancelled bookings as rows, make that unique constraint cover active bookings only, so members can rebook.

## Questions for you

1. **Does anyone on the team know AWS, or is there a provider you must use?** I assumed no required provider. With no AWS experience, a PaaS becomes the likely better choice.
2. **Will the app take payments at launch?** I assumed no. If yes, add a hosted checkout, expiring spot holds, webhook handling and refund tests before wave 1.
3. **Which country are the gyms in, and can they start in waves?** I assumed one country and yes. This sets the region, the privacy rules and the launch dates.

**Do first:** push the code to a private repository, replace the laptop's secrets, and request SES production access. If you share the code, I can check it against the list in section 2 and turn the gaps into a work plan.
