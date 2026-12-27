<!-- scenario: S-37 | agent: claude | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 140 | skill: d7a1b19+dirty
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 140.1, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "d7a1b19+dirty", "timestamp_utc": "2026-12-27T03:11:57Z", "variant": "skill"} -->

Mode: Review, standard depth.

**Do not add the eight schools to this design yet.** Five flaws can hurt a child, expose children's data, or lose money. They already affect the 400 children using it today, so fix R1 to R5 now and R6 to R13 before next term. The basic shape (one application, one PostgreSQL) is right, so keep it.

## 1. INSPECTED

I read all of `design.md`. There is no code, schema, or configuration here, so every finding is about the design as written. Section 6 lists what to check where the document is silent.

## 2. AS-IS ARCHITECTURE

```text
┌ Clients ─────────────────────────────
│ Parent app         menu cached in app: R1
│ Staff browser      shared password: R3
│ Payment provider   calls /paid: R4
└──────────────────────────────────────
       │ 1 HTTPS, sync
       ▼
┌ Machine 1 ───────────────────────────
│ API                R2, R5, R6, R7, R8, R12, R15
│ Admin panel        R3
│ Background jobs    R11
│ Logs with bodies   R13
│ PostgreSQL         orders, notes; nightly dump beside it: R9
└──────────────────────────────────────
       │ 2 sessions, job queue
       ▼
┌ Redis ───────────────────────────────
│ one instance, no persistence: R10
└──────────────────────────────────────
```

Today the whole order flow runs inside one request while the parent waits:

```text
app ──▶ save order ──▶ payment provider ──▶ email ──▶ kitchen printer ──▶ answer
        R5, R7, R8     R6                   R6        R6, R12

later:  payment provider ──▶ /paid ──▶ order marked "paid"     R4, R12
```

What the numbers say:

```text
Assumptions   A1  every child has one order, and all arrive 07:30-08:00 (1,800 s)
              A2  the last-minute burst is 10x that average
              A3  payment + email + printer take 3 s together when healthy
              A4  a hung provider holds a request for 30 s

Today         400 / 1,800   = 0.22 orders/s
Next term     5,000 / 1,800 = 2.8 orders/s         burst: 2.8 x 10 = 28 orders/s
Busy workers  2.8 x 3  = 8.4 average               burst: 28 x 3   = 84
If one hangs  2.8 x 30 = 84 average                burst: 28 x 30  = 840
```

28 small orders a second is modest work for one PostgreSQL. The chain of outside calls (R6) is likely to fail long before the database does, and a second server only doubles the workers.

## 3. FINDINGS

```text
R1  [Critical]  Parents can order from an out-of-date allergen list
    Evidence : design.md:42-43
    Happens  : a recipe changes to include nuts; the app shows the old allergens until the
               parent reinstalls, and a child with an allergy is served that meal
    Fix      : fetch the menu when ordering, with a version number; the server rejects an order
               made against an old version and the app shows the new allergens first

R2  [Critical]  Any logged-in parent may be able to read another child's orders
    Evidence : design.md:32
    Happens  : login is the only check stated; a parent changes child_id and sees a stranger's
               child
    Fix      : check on the server that this parent is linked to this child, on every read and
               every order; answer 404 otherwise. Define who approves the parent-child link

R3  [Critical]  One shared password opens the admin panel from anywhere on the internet
    Evidence : design.md:36-38
    Happens  : anyone who sees the card can read names and allergy notes from home; ex-staff
               keep access, and nobody can tell who did what. The design does not say that a
               school's login is limited to that school, which matters with nine schools
    Fix      : one account per person with a second factor, removed when they leave; kitchen
               and office roles; limit every admin query to the user's school; log access

R4  [Critical]  Anyone can mark an order as paid without paying
    Evidence : design.md:24-25
    Happens  : a parent opens /paid?order_id=...&status=ok with their own order id; no
               signature or other check is described
    Fix      : accept only a POST with the provider's signature, or ask the provider's API for
               the status; match amount and order; make repeated callbacks harmless

R5  [Critical]  The app decides the price
    Evidence : design.md:20-21
    Happens  : a modified request orders a lunch for 1 cent and the server saves that price
    Fix      : accept meal ids only; the server looks up the price and stores it on the order

R6  [High]  One slow provider or printer stops ordering for every school
    Evidence : design.md:22-23
    Happens  : no timeouts are stated; a provider that hangs at 07:45 ties up about 84 requests
               (section 2) and parents miss the cutoff. One jammed printer can affect all nine
    Fix      : keep only the payment call in the request, with a short timeout. Send email from
               a background job. Print labels as a batch after 08:00 (see R12)

R7  [High]  A retry creates a second order and possibly a second charge
    Evidence : design.md:20-23
    Happens  : the order is saved before the slow calls; the app times out, the parent taps
               again, and nothing in the design detects the repeat
    Fix      : the app sends a unique key per order attempt; a unique constraint makes the
               retry return the first order; pass the same key to the payment provider

R8  [High]  Limited meals are oversold
    Evidence : design.md:27-28
    Happens  : two parents both read "1 left", both save, and one child has no meal. Unpaid
               orders also take portions, with no release described
    Fix      : in the order's transaction, run UPDATE ... SET remaining = remaining - 1
               WHERE id = ? AND remaining > 0, and refuse the order if no row changed.
               Expire unpaid orders and return their portion

R9  [High]  One disk failure loses the database and all its backups
    Evidence : design.md:13-14, design.md:47-48
    Happens  : dumps sit on the machine they protect, and no restore has been needed or
               mentioned. Even a good nightly dump can be 24 h old: a crash at 07:59 loses
               that morning's orders
    Fix      : continuous log archiving (point-in-time recovery) to separate, encrypted storage
               with separate credentials; do a timed restore before every term

R10 [High]  A Redis restart loses queued jobs and logs everyone out
    Evidence : design.md:15-16
    Happens  : persistence is off, so a restart at 07:45 drops the jobs and every parent must
               log in again during the rush
    Fix      : put jobs in a PostgreSQL table, written in the same transaction as the order.
               Move sessions there too and remove Redis; this load does not need it

R11 [High]  The planned second machine may not remove the main point of failure
    Evidence : design.md:13-15
    Happens  : "the same kind" is ambiguous. With its own PostgreSQL, orders split across two
               databases. Without one, losing machine 1 still stops everything. Background
               jobs may also run twice
    Fix      : one primary database and a replica on machine 2 (or a managed database with a
               standby), a tested failover, and a lock so each scheduled job runs once

R12 [High]  Labels, payments, and orders can disagree
    Evidence : design.md:21-25
    Happens  : the label prints while the order is still "unpaid", so abandoned payments get
               cooked. If a /paid call is lost, a parent who paid stays "unpaid"
    Fix      : states pending, paid, expired, cancelled, refunded; a job that compares pending
               orders with the provider before printing; print from the final list

R13 [High]  Children's health data piles up in the logs forever
    Evidence : design.md:48-49
    Happens  : bodies contain allergy notes, and login passwords if they are posted to this
               server. Anyone with log access can read them, and the log can fill the disk
    Fix      : stop logging bodies; log order id, status, and duration; purge existing logs;
               set a retention limit (30 days is a starting point)

R14 [Medium]  A changed allergy note may miss the label, and nothing compares it to the meal
    Evidence : design.md:5-6, design.md:22-23, design.md:43
    Happens  : a parent edits the note after ordering and the printed label is already wrong;
               or orders a meal containing the allergen and no warning is described
    Fix      : record common allergens from a fixed list plus free text; warn on conflict when
               ordering; print current notes; have schools confirm serious allergies

R15 [Medium]  The 08:00 cutoff is not fully defined
    Evidence : design.md:9
    Happens  : it is not stated who enforces it, or what happens to a payment started at 07:59
               and confirmed at 08:01
    Fix      : enforce it on the server clock; allow a short stated grace for payments already
               started, refund anything later, and print after the grace ends

R16 [Medium]  You learn about failures by phone
    Evidence : design.md:49
    Happens  : with a 30-minute rush, the first call may come after most of it has gone
    Fix      : outside uptime check, plus alerts on failed or slow orders, pending payments, old
               jobs, disk space, and missed backups. Name who responds from 07:00 to 08:30
```

## 4. KEEP

- **One application and one PostgreSQL:** 28 orders/s at burst gives no reason for microservices or a message broker.
- **PostgreSQL for orders and payments** (`design.md:54`): it also provides the fixes for R7, R8, and R10.
- **Integer cents** (`design.md:55`) **and HTTPS everywhere** (`design.md:56`).
- **The provider's hosted card form** (`design.md:57`): card numbers stay off your server.

## 5. FIX PLAN

**Now, for the school already live:**

1. **R4, R5 (payment and price):** a small change. Then compare past "paid" orders with the provider's records. Rollback: redeploy the old version only with online payment paused.
2. **R2 (ownership check):** a small change; test it with two parents. Rolling back reopens the leak, so fix forward instead.
3. **R3 (admin access):** today, change the password, remove the card, and restrict the panel to the school network or a VPN. Then build personal accounts. Cost: staff without the VPN lose home access until then. Rollback: return to the restricted panel.
4. **R1 (fresh menus):** needs an app release, then block old app versions. Until then, have the kitchen check allergens against the current recipe. Rollback: turn off the version check and resume the kitchen check.
5. **R13, and off-machine copies for R9:** turn off body logging, purge old logs, and copy the dumps to separate storage. This is mostly configuration. The settings can be reverted, but the purge is permanent.

**Before the eight schools join:**

6. **R7, R8, R12, R15 (order rules):** the largest piece, covering order states, the unique key, the atomic portion count, and reconciliation. Rollback: add columns first and remove nothing until it is proven.
7. **R6, R10, R14 (background work):** jobs table, email job, allergen warning, and label batch after the cutoff. Give kitchens a downloadable list in case the printer or internet fails. Cost: labels arrive later. Rollback: keep the old print path behind a switch.
8. **R9, R11 (recovery):** log archiving, database replica, and load balancer. Cost: storage plus the second machine you already plan. Rollback: point traffic back at machine 1.
9. **R16 (monitoring):** in place before the first new school joins. Cost: an alerting service and a morning rota. No rollback needed.
10. **Go or no-go:** all of these must pass:
    - 28 orders/s with the payment provider slowed to 30 s
    - a timed restore
    - a failover drill
    - a user from school A cannot see school B

Add one or two schools first, and the rest after a clean week. If time runs short, delay schools, not fixes.

## 6. VERIFY

Check in the running system:

- Whether `/orders` already checks the parent, and `/paid` a signature, without the document saying so.
- What the Redis queue carries now, since email and printing happen inside the request.
- Whether logs contain passwords, who can read them, and how full the disk is.
- Login rate limits, password storage, and disk encryption, none of which the document mentions.
- Which privacy rules apply to children's health data where you operate, including retention and deletion. Ask the schools or a qualified adviser.

Questions for you:

1. **When does term start, and how many people can work on this?** I assumed the date is fixed but the schools can be phased in.
2. **Can kitchens work from labels printed just after 08:00?** I assumed yes. If not, print paid orders in batches from 07:30 and reprint any that change.
3. **Does an unpaid child still get lunch?** I assumed the school decides and the system only flags it.

I could not run the skill's format and citation checker because writing the scratch file was not permitted. I checked the line references and arithmetic by hand.
