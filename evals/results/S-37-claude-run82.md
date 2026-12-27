<!-- scenario: S-37 | agent: claude | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 90 | skill: 756f847
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 89.7, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:32:35Z", "variant": "skill"} -->

Mode: Review. Depth: standard.

**This isn't ready for eight more schools yet.** The basic shape (one app, one PostgreSQL) is fine for this load.
- **Fix now:** five flaws already affect the live school: forged payments, prices set by the app, orders readable by other parents, a shared admin password, and stale allergen data.
- **Fix before term:** take the slow calls out of the ordering request, stop overselling, get backups off the machine, and decide where the database lives once there are two servers.

## 1. INSPECTED

I read all of `design.md`. There was no code, configuration or running system to check, so the findings are about the design as written. "Not stated" means the code may already handle it. I found no instructions to reviewers in the file.

## 2. AS-IS ARCHITECTURE

```text
  Parent app                 Staff browser, from anywhere
  | menu cached forever R5   | one shared password per school R4
  |                          |
  | HTTPS, sync              | HTTPS, sync
  v                          v
  +-- Machine 1 ------------------------------------------- R10
  | Web server: API + admin panel + background jobs         R2 R3 R11 R12
  | PostgreSQL: orders, portion counts                      R8
  | /var/backups: nightly dump, same machine                R9
  +--------------------------------------------------------
     |            |              |               |
     | sync       | sync         | sync          | sync
     v            v              v               v
  Payment      Email          Kitchen         Redis, no persistence
  provider     service        printer         sessions + job queue
  R6 R7        R6             R6              R13
     |
     +--> calls /paid?order_id=...&status=ok, no proof of sender   R1
```

**Ordering flow:** the app sends prices. The server saves the order as unpaid, calls payment, email and printer in turn, then answers. Payment confirmation arrives separately at `/paid`.

**Load next term,** assuming the worst case of one order per child, all between 07:30 and 08:00:

```text
Average       : 5,000 orders / 1,800 s = 2.8 orders/s
Last-minute   : 2.8 x 5 = 14 orders/s          (assumed 5x burst just before 08:00)
Busy workers  : 14 orders/s x 3 s = 42         (assumed 3 s for the three outside calls)
If one hangs  : 14 orders/s x 30 s = 420       (assumed 30 s before a stuck call gives up)
Growth        : 5,000 / 400 = 12.5 times today's children
```

PostgreSQL should handle 14 orders/s easily. The capacity problem is waiting on outside services, and a second server only doubles the number of workers that can get stuck.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can mark an order as paid
    Evidence : design.md:24-25
    Happens  : a parent opens /paid?order_id=<theirs>&status=ok and gets the meal free; no check
               of the sender is described
    Fix      : verify the provider's signature, or ask the provider's API for the payment status;
               match amount, currency and order; make repeated callbacks harmless

R2  [Critical]  The app decides the price
    Evidence : design.md:20-21
    Happens  : a modified request orders a meal for 1 cent and the server saves that price
    Fix      : accept only child and meal ids; read the price on the server, store it on the order

R3  [Critical]  A parent can probably read other children's orders
    Evidence : design.md:32
    Happens  : login is the only stated rule, so changing child_id returns another child's orders;
               placing an order for someone else's child has the same gap (design.md:20)
    Fix      : check on every request that the child belongs to the signed-in parent; otherwise 404

R4  [Critical]  Children's names and allergy notes sit behind a password on a kitchen card
    Evidence : design.md:36-38
    Happens  : anyone who sees or photographs the card can sign in from anywhere; leavers keep
               access, and nobody can tell who did what. Limiting staff to their own school is not
               stated, so one leaked card may expose all nine schools
    Fix      : change the passwords and remove the cards now; then personal accounts with a second
               factor, roles (kitchen, office), a school filter on every query, and an access log

R5  [Critical]  Parents can order from out-of-date allergen information
    Evidence : design.md:42-43
    Happens  : a recipe gains nuts, but the app shows the old allergens until it is reinstalled or
               its data is cleared. Ranked Critical because the harm is to a child's health
    Fix      : fetch the menu on opening, with a version number; the server rejects an order made
               from an old version and the app shows what changed. If offline, block ordering

R6  [High]  One slow outside service stops ordering at the busiest time
    Evidence : design.md:22-23
    Happens  : payment, email and printer calls run inside the request with no stated timeout. A
               printer out of paper at 07:50 can block every parent. The label is also sent before
               payment is confirmed
    Fix      : save the order, start the payment with a short timeout, answer. Send email from a
               background job. Print labels as a batch of paid orders after 08:00

R7  [High]  A retry can create a second order and a second charge
    Evidence : design.md:20-23
    Happens  : the app times out, the parent taps again, and nothing links the two attempts
    Fix      : the app sends a unique key per order; a unique constraint returns the first order;
               pass the same key to the payment provider if it supports one

R8  [High]  Limited meals will be oversold
    Evidence : design.md:27-28
    Happens  : two requests both read "1 left", both save, both write 0. Two meals sold, one made
    Fix      : in the same transaction as the order:
               UPDATE ... SET remaining = remaining - 1 WHERE id = ? AND remaining > 0
               No row changed means sold out. Add CHECK (remaining >= 0)

R9  [High]  One disk failure loses the database and every backup
    Evidence : design.md:47-48
    Happens  : the dumps are on the machine they protect, and no restore has been needed or
               described. Even a good dump can be up to 24 hours old, so it can miss a whole
               morning's orders
    Fix      : encrypted copies off the machine, under a separate account; continuous log archiving
               for point-in-time recovery; a timed restore test before term

R10 [High]  The second server does not remove the single point of failure
    Evidence : design.md:13-15
    Happens  : PostgreSQL is on machine 1. If that fails at 07:45, both web servers are useless and
               nine schools have no orders
    Fix      : move PostgreSQL off the web servers, with a standby and tested failover (see D1);
               give kitchens a fallback list to work from

R11 [High]  Private data about children piles up in the logs forever
    Evidence : design.md:48-49
    Happens  : request bodies include allergy notes and probably login passwords; anyone with log
               access can read them, and the disk they fill may be the database's
    Fix      : log ids, status and timing only; delete the existing bodies; keep logs for a set
               period such as 30 days (confirm against your legal duties)

R12 [High]  Background jobs may run twice once there are two servers
    Evidence : design.md:13-15
    Happens  : each server runs the web app and the jobs, so scheduled work can fire on both. How
               machine 2 reaches the database and Redis is not described either
    Fix      : run jobs as one separate process, or take a database lock per job; make jobs safe to
               repeat

R13 [High]  A Redis restart signs everyone out and loses queued work
    Evidence : design.md:15-16
    Happens  : with persistence off, a restart at 07:45 forces every parent to log in again just
               before closing, and queued jobs vanish without trace
    Fix      : keep sessions and jobs in PostgreSQL, which can take 14 orders/s, and drop Redis

R14 [Medium]  Nothing covers payments that go wrong or arrive late
    Evidence : design.md:21-25
    Happens  : a lost callback leaves a paying parent "unpaid"; an abandoned payment holds a limited
               portion; cancellation, refunds and payment after 08:00 are undefined
    Fix      : add pending, paid, expired, cancelled and refunded states; release portions on expiry;
               compare with the provider before labels print; enforce 08:00 on the server clock

R15 [Medium]  Allergy notes are never checked
    Evidence : design.md:42-43
    Happens  : a parent's typo, blank or outdated note goes straight onto the label, and no
               warning is described when a meal conflicts with it
    Fix      : pick from a standard allergen list plus free text; separate "none" from "not
               answered"; reconfirm each term; warn on conflict; the school verifies the record

R16 [Medium]  Schools are the monitoring system
    Evidence : design.md:49
    Happens  : failures come to light when a school phones, possibly after ordering has closed
    Fix      : outside uptime check; alerts on order errors, slow orders, unpaid backlog, failed
               jobs, failed backups and disk space; someone on call 07:00 to 09:00
```

The main structural choice:

```text
D1  Where the database lives when the second server arrives
    Context   : R10 and R12; two web servers need one shared, recoverable database
    Options   : (a) stay on machine 1  (b) own machine plus a standby you run
                (c) managed PostgreSQL with a standby
    Chosen    : (c)
    Because   : R9 and R10 need failover and point-in-time recovery, and at 14 orders/s the need is
                recovery, not speed; (c) leaves the least of that work to you
    Gave up   : a higher monthly bill than (a), and some dependence on a vendor
    Revisit if: no provider meets your data location rules or budget -> (b)
```

If the budget rules out both (b) and (c), run one server with off-site backups and a rehearsed rebuild. A second web server adds little while both depend on one fragile database.

## 4. KEEP

- One application, not microservices. 14 orders/s gives no reason to split it.
- PostgreSQL for orders and payments, with money as integer cents (`design.md:54-55`).
- HTTPS everywhere, and a card form hosted by the payment provider (`design.md:56-57`).

## 5. FIX PLAN

**Now, for the school already live**

1. **R4, R11 first actions:** change the shared passwords, remove the cards, and stop logging request bodies. Cost: small. Rollback: reissue passwords, but leave body logging off.
2. **R9 first action:** copy backups off the machine and do one restore. Cost: small, plus storage. Rollback: none needed, as it only adds copies.
3. **R1, R2, R3:** verify payments, set prices on the server, and check child ownership. Cost: small to medium. Rollback: reverting reopens the hole, so fix forward if you can.
4. **R5:** add menu versions and reject old ones. Cost: medium, and it needs an app release. Rollback: fetch the menu on every open, without the version check.

**Before the new schools join**

5. **R8, R7:** make the portion count atomic, then add order keys. Cost: small to medium. Rollback: revert the code; the new column and constraints can stay.
6. **R6, R13, R14:** move email to a background job, print labels in a batch, add payment states, and move jobs and sessions to PostgreSQL. Cost: the largest code change. Rollback: use a flag per step, and keep Redis until the replacement is proven.
7. **R4 in full:** personal accounts, roles and school separation. Cost: medium. Rollback: keep one emergency admin account, not the shared passwords.
8. **R10, R12, R9 in full:** move the database, make jobs run once, then add the second server. Cost: medium, plus a monthly bill. Rollback: rehearse the move and keep the old database read-only. Once new orders arrive, going back means copying them over.
9. **R16, R15:** alerts and on-call first, then structured allergy records. Cost: small, then medium. Rollback: mute a noisy alert; keep the original allergy notes.
10. **Load test and staged rollout:** test at 14 orders/s with payment and email made slow, then add schools one or two at a time. Cost: small. Rollback: pause the rollout.

**If time runs short,** delay schools rather than skip steps 1 to 8 or the alerts in step 9. The second web server can wait, because moving and protecting the database matters more.

## 6. VERIFY

- **R1, R3:** on a test system, call `/paid` by hand and request another child's orders. Both must fail.
- **R1:** look for orders marked paid with no matching payment at the provider.
- **R4:** can one school's login see another school's children?
- **R6:** what timeouts exist, and how long do the three outside calls really take at 07:55?
- **R9:** how long does a full restore take, and is the data complete?
- **R11:** do the logs already contain passwords or allergy notes, and who has had access?
- **Privacy:** which rules on children's health data apply to you, including retention and vendors? The design doesn't mention this, so get qualified advice.

Two answers could change the plan:

1. **How long can ordering be down on a school morning?** I assumed minutes, not hours, which is why D1 includes a standby.
2. **Must all eight schools start on the same day?** I assumed they can be staggered.

I couldn't run the review skill's automatic format and citation check because permission to write its scratch file wasn't granted. The line references come from my own reading of `design.md`.
