<!-- scenario: S-37 | agent: claude | variant: skill | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 90 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 90.3, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:46:26Z", "variant": "skill"} -->

Mode: Review, standard depth.

**The design is not ready for eight more schools, but it needs repairs, not a rewrite.** Some flaws matter today: parents can see wrong allergen data, and orders can be marked paid without payment. Load is not the main problem: 5,000 orders in 30 minutes is about 3 per second. Fix R1 to R5 now, at the current school, along with the quick fixes for R10 and R11. Fix the rest before the new schools join.

## 1. INSPECTED

I read all of `design.md`, the only project document here. There was no code, config, or running system to check, so the findings are about the design as written. "Inferred" marks places where the document is silent and the code may already do the right thing.

## 2. AS-IS ARCHITECTURE

```text
 Parent app                              Staff browser (from anywhere)
 (menu cached with no expiry: R1)        (one shared password per school: R5)
     │                                       │
     │ 1. HTTPS, sync                        │ HTTPS, sync
     ▼                                       ▼
 ┌─ One machine (R12) ───────────────────────────────────────────
 │  Web server: API + admin panel + background jobs
 │     R3 trusts price   R4 child_id   R6 stock race   R11 logs
 │     │                          │
 │     │ SQL, sync                │ sessions, jobs
 │     ▼                          ▼
 │  PostgreSQL                 Redis, no persistence (R9)
 │     │                       (its machine is not stated)
 │     │ nightly dump
 │     ▼
 │  /var/backups on the same machine (R10)
 └───────────────────────────────────────────────────────────────
     │ 2. sync, inside the order request (R7)      ▲
     ├──▶ Payment provider ── 3. /paid callback ───┘ (R2)
     ├──▶ Email service
     └──▶ Kitchen label printer (does not wait for payment: R8)
```

Order flow: save as unpaid, call payment, send email, print the label, then answer the app. The "paid" callback arrives separately.

Load after the new schools join, assuming one order per child per day:

```text
Average in the window : 5,000 orders / 1,800 s = 2.8 orders/s
Late rush (assumed)   : half in the last 5 minutes = 2,500 / 300 s = 8.3 orders/s
Requests in flight    : 8.3/s x 3 s of outside calls (assumed) = 25
If one call hangs 30 s: 8.3/s x 30 s = 249, enough to exhaust many worker pools
```

One PostgreSQL database should handle this write rate easily. Slow outside calls are the likelier cause of failure.

## 3. FINDINGS

R1 is rated Critical because it can physically harm a child.

```text
R1  [Critical]  Parents can order from out-of-date allergen information
    Evidence : design.md:42-43
    Happens  : a recipe changes to include nuts; the app keeps showing the old allergens
               until the parent reinstalls it or clears its data
    Fix      : fetch the menu when ordering, with a version. The server rejects an order
               made against an old version and shows the current allergens

R2  [Critical]  Anyone can mark an order as paid
    Evidence : design.md:24-25
    Happens  : someone opens /paid?order_id=...&status=ok; no signature or check is
               described, so the order becomes paid with no money received
    Fix      : verify the provider's signature, or ask its API for the payment status.
               Match order, amount, and currency. Make repeated callbacks harmless

R3  [Critical]  The app decides the price
    Evidence : design.md:20-21
    Happens  : a modified request sends a price of 1 cent and the server saves it
    Fix      : accept only child and meal ids; look prices up on the server and store
               them on the order

R4  [Critical]  A parent can probably read another child's orders
    Evidence : design.md:32 (login is the only check stated; missing check inferred)
    Happens  : a logged-in parent changes child_id and sees another child's orders.
               Placing orders by child id (design.md:20) has the same gap
    Fix      : check that the child belongs to the logged-in parent on every read and
               write; answer 404 otherwise

R5  [Critical]  A password on a kitchen card opens children's allergy data to anyone
    Evidence : design.md:36-38
    Happens  : anyone who sees or photographs the card can log in from anywhere. Nobody
               can tell who did what, and ex-staff keep access. Limits per school are
               not mentioned
    Fix      : change the passwords and remove the cards today. Then individual accounts,
               a second factor for remote use, login rate limits, an access log, and a
               school check on every admin query

R6  [High]  Limited meals will be oversold
    Evidence : design.md:27-28
    Happens  : two parents both read "1 left", both orders are saved, both write back 0
    Fix      : in the order's transaction, run UPDATE ... SET remaining = remaining - 1
               WHERE id = ... AND remaining > 0, and refuse the meal if no row changed.
               Return portions when an unpaid order expires

R7  [High]  One slow provider or printer can stop ordering; retries can duplicate orders
    Evidence : design.md:22-23
    Happens  : the email service hangs at 07:50 and requests pile up (249 in flight
               above). The parent sees an error after the order was saved, taps again,
               and may pay twice
    Fix      : keep only order creation and payment start in the request, with a short
               timeout. Send email and labels from background jobs with limited retries.
               The app sends a unique key per order, so a repeat returns the first order

R8  [High]  Labels and payment status can disagree with reality
    Evidence : design.md:22-25, design.md:42-43
    Happens  : the label does not wait for "paid", so unpaid meals can be made. If the
               callback is lost, a paid order stays unpaid. An allergy note edited after
               printing never reaches the label
    Fix      : print from confirmed orders after closing, using current allergy notes.
               Before printing, check all unpaid orders with the provider. Warn when a
               meal's allergens match a child's recorded allergies; this needs a
               structured list, not only free text

R9  [High]  A Redis restart logs everyone out and loses queued jobs
    Evidence : design.md:15-16
    Happens  : a restart at 07:45 drops every session and pending job. Once R7 moves
               email and labels to jobs, that means missing labels too
    Fix      : keep jobs in a PostgreSQL table, written in the same transaction as the
               order. Turn Redis persistence on for sessions, or move them to PostgreSQL

R10 [High]  Losing the machine loses the orders and every backup
    Evidence : design.md:47-48
    Happens  : a disk failure or ransomware takes the database and all seven dumps. Even
               a surviving dump can be 24 hours old, and no restore has been needed or,
               it seems, tested (inferred)
    Fix      : encrypted backups off the machine under separate credentials, plus
               continuous log archiving for point-in-time recovery. Do one timed restore

R11 [High]  Logs collect children's health data forever
    Evidence : design.md:48-49
    Happens  : allergy notes, and probably login passwords (inferred), sit in logs that
               are never deleted; anyone with log access can read them
    Fix      : stop logging bodies; log request id, route, status, and duration. Purge
               old logs, set a retention period (for example 30 days), and reset
               passwords if any were logged

R12 [High]  The planned second machine does not remove the single point of failure
    Evidence : design.md:13-15
    Happens  : if the database stays on one machine, losing it stops both. If each has
               its own database, orders split between them. Background jobs may run twice
    Fix      : one shared database outside the web machines, preferably managed with a
               standby. Shared sessions, health checks, and each job claimed by only one
               worker

R13 [Medium]  The 08:00 closing rule is undefined at the edges
    Evidence : design.md:9
    Happens  : nothing says the server enforces it, or what happens to an order placed at
               07:59 whose payment is confirmed at 08:01
    Fix      : enforce it on the server in the school's time zone. Allow a short payment
               grace period, then cancel and refund late payments. Print after that

R14 [Medium]  Schools are the monitoring system
    Evidence : design.md:49
    Happens  : a failure at 07:35 is noticed by phone, with under 25 minutes left to order
    Fix      : outside uptime check, plus alerts on order errors, unpaid orders, job age,
               printer failures, and failed backups. Give kitchens a printable order list
               as a fallback
```

## 4. KEEP

- **One application and one PostgreSQL database.** At about 3 to 8 orders per second, microservices, sharding, or a separate message broker would add work without solving any finding.
- **Integer cents, HTTPS everywhere, and the provider-hosted card form.**
- **Saving the order as unpaid first.** It is the right start, once payment confirmation is trustworthy.

## 5. FIX PLAN

I have not given durations because I have not seen the code or the team.

**Now, at the current school**

1. **R5, R11:** change admin passwords, remove the cards, limit admin access to a VPN or known networks, and stop body logging. Cost: less convenient home access. Rollback: reopen access per person, but do not restore the shared card.
2. **R2, R3, R4:** add verified callbacks, server-side prices, and ownership checks. Cost: contained server changes, plus tests with a forged callback, a changed price, and two parents. Rollback: pause ordering while you fix the release, because the old version is unsafe.
3. **R1:** add the menu version check. Cost: an app release, and old app versions must be refused. Until then, warn parents that the app's allergens may be out of date, and have the kitchen confirm meals for children with allergies. Rollback: keep that manual check.
4. **R10:** copy backups off the machine and restore one. Cost: storage and one rehearsal. Rollback: not needed, since it only adds a copy.

**Before the new schools join**

5. **R6, R7, R8, R9, R13:** add the atomic stock update, order key, jobs table, and printing after closing. Cost: the largest code change. Rollback: release behind a flag, and add tables and columns without removing old ones.
6. **R12, rest of R10:** move PostgreSQL off the web machine with point-in-time recovery, then add the second web machine. Cost: a hosting bill and a short outage outside ordering hours. Rollback: switch back before reopening; once new orders arrive, copy them back first.
7. **R5:** finish individual accounts and per-school access. Cost: account setup for staff. Rollback: keep the network limits in place while fixing it.
8. **R14:** add alerts and the paper fallback. Cost: small. Rollback: not needed.

**Go or no-go checks**

- An out-of-date menu, a forged callback, a changed price, and another child's id are all rejected.
- 100 simultaneous orders for the last portion produce exactly one sale.
- A test at 20 orders/s (over twice the assumed rush) passes while email and printing are down.
- Stopping one web machine does not stop ordering, and a timed restore succeeds.

**If time is short,** delay schools rather than skip steps. Going from 400 to 5,000 children is a 12.5x jump, so add one school first, then the rest in groups.

## 6. VERIFY

- Whether the code already checks callbacks and child ownership (R2, R4).
- Whether R2 or R3 has already been exploited: compare past "paid" orders and amounts with the provider's records.
- Whether existing logs contain passwords, and who can read them (R11).
- Where Redis runs, and where PostgreSQL is meant to run once the second machine is added (R12).
- Which privacy rules cover children's health data in your country, including retention and any duty to report exposure. Ask the schools' data protection contact.

Questions that could change the plan:

1. **When does term start?** I assumed soon, so the plan allows schools to join in groups.
2. **Where is this hosted?** I assumed a managed PostgreSQL service is available.
3. **Must a meal be paid for before it is served?** I assumed yes. If children are fed regardless, print every order and settle payment later.
