<!-- scenario: S-37 | agent: claude | variant: skill | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 60 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 59.6, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:43:14Z", "variant": "skill"} -->

Mode: Review. Depth: standard.

- **Fix now, not next term:** five flaws already put the current 400 children's data, money or safety at risk (R1 to R5).
- **Fix before the new schools join:** orders can be duplicated or oversold, or stall when a provider is slow. One machine failure could lose both the database and its backups.
- **Load is not the main problem:** 5,000 children is a small load. The second machine helps only if the database, sessions and jobs are moved first.

Follows: OWASP API Security Top 10 (object-level authorization), transactional outbox, idempotency keys, 3-2-1 backups.

## 1. INSPECTED

I read all of `design.md` (57 lines). I saw no code, configuration or running system, so where the design is silent, the control may still exist in the code. Those findings are marked "(not stated)". I found no instructions aimed at reviewers in the file.

## 2. AS-IS ARCHITECTURE

```text
  Parent app (menu cached with no expiry: R5)
      |
      | HTTPS, sync: child id, meal ids, prices (R1, R3, R9)
      v
  | Machine 1 (R11)
  |   API + admin panel + background jobs  <--- HTTPS --- Staff, from anywhere (R4, R13)
  |   PostgreSQL (R8)
  |   /var/backups (R10), request logs (R12)
      |
      |-- sync --> Payment provider --- /paid?order_id&status=ok ---> API (R2)
      |-- sync --> Email service
      |-- sync --> Kitchen printer (R6, R7)
      |
      '-- sync --> Redis, no persistence: sessions + job queue (R11)

  Planned: load balancer + machine 2 "of the same kind" (R11)
```

Order flow: save as unpaid, call payment, send email, print the label, then answer the app. The payment callback marks the order paid separately, so **the label can print before payment**.

```text
Assumption A1: every child has one order, all placed between 07:30 and 08:00
Assumption A2: the busiest moment is 10 times the average for that window

Today          :   400 / 1,800 s = 0.22 orders/s
Next term      : 5,000 / 1,800 s = 2.8 orders/s; A2 peak = 28 orders/s
Provider at 3 s: 28 x 3  = 84 requests open at once
Provider at 30s: 2.8 x 30 = 84 requests open at once, even at the average rate
```

One database should handle this rate. The danger is waiting on outside services (R8 and R11 are correctness and failure problems, not load problems).

## 3. FINDINGS

```text
R1  [Critical]  Parents can choose their own price
    Evidence : design.md:20-21
    Happens  : a modified app sends a price of 1 cent; the server saves and uses it
    Fix      : accept meal ids only; look up prices on the server and store them on the order

R2  [Critical]  Anyone can mark an order as paid
    Evidence : design.md:24-25 (no signature or amount check stated)
    Happens  : someone opens /paid?order_id=123&status=ok and gets a free lunch
    Fix      : verify the provider's signature, or query its API; match order, amount, currency;
               make repeated callbacks harmless

R3  [Critical]  A parent can read another child's orders
    Evidence : design.md:32 (login is required; an ownership check is not stated)
    Happens  : a logged-in parent changes child_id and sees another child's orders
    Fix      : check that the child belongs to the parent on every read and write, including
               order creation and allergy notes; answer 404 otherwise

R4  [Critical]  One shared, displayed password opens the admin panel from anywhere
    Evidence : design.md:36-38
    Happens  : anyone who sees the card, or a former employee, can read children's names and
               allergy notes from home; nobody can tell who did it
    Fix      : change the passwords and remove the cards now; then individual accounts, MFA,
               roles, an access log, and removal of leavers

R5  [Critical]  Parents can order from out-of-date allergen information
    Evidence : design.md:42-43 (ranked Critical because a child could be physically harmed)
    Happens  : a recipe gains nuts; the app shows the old allergens until it is reinstalled
    Fix      : fetch the menu when ordering; send its version with the order; the server rejects
               an old version. If allergens change after ordering, alert parents and kitchen

R6  [High]  Labels can print for unpaid orders, and payments can go unrecorded
    Evidence : design.md:21-25
    Happens  : payment fails after the label prints, so the meal is free; or a callback is lost,
               so a parent who paid still shows as unpaid
    Fix      : print only after confirmed payment; compare unpaid orders with the provider
               regularly; define expired, cancelled, and refunded states

R7  [High]  A slow provider or printer blocks ordering in the busiest half hour
    Evidence : design.md:22-23
    Happens  : at 30 s per call, about 84 requests are stuck at the average rate; parents time out
    Fix      : keep only payment setup in the request, with a short timeout; send email and
               labels from a durable job queue with limited retries

R8  [High]  Limited meals can be oversold
    Evidence : design.md:27-28
    Happens  : two parents both read "1 left"; both orders are saved
    Fix      : in the order transaction, UPDATE ... SET remaining = remaining - 1
               WHERE meal_id = ? AND remaining > 0; no row changed means sold out.
               Return the portion when an unpaid order expires

R9  [High]  A retry can create a second order, charge, and label
    Evidence : design.md:20-23 (no protection against repeats stated)
    Happens  : the app times out, the parent taps again, and both orders go through
    Fix      : the app sends one unique key per order attempt; enforce it with a unique
               constraint and pass a key to the payment provider too

R10 [High]  Losing the machine loses the database and every backup
    Evidence : design.md:14, design.md:47-48
    Happens  : a disk failure destroys both; even a usable dump can be nearly 24 hours old and
               miss that morning's orders and payments; no restore has been tried
    Fix      : encrypted copies off the machine in a separate account, point-in-time recovery,
               and a timed restore test

R11 [High]  The second machine does not remove the single points of failure
    Evidence : design.md:13-16, design.md:53
    Happens  : if each machine has its own PostgreSQL, orders split between them; if they share
               machine 1's, its failure still stops everything. Nightly jobs may run twice.
               A Redis restart logs everyone out and loses queued jobs
    Fix      : one shared database off the web machines, with a standby; keep sessions and jobs
               in PostgreSQL; make each scheduled job run once

R12 [High]  Private data collects in the logs forever
    Evidence : design.md:48-49
    Happens  : request bodies can include allergy notes and login passwords; anyone with log
               access, or a leaked log, exposes them
    Fix      : stop logging bodies; log ids and outcomes only; purge old logs; set a retention
               period for logs, orders, and allergy notes

R13 [High]  Staff may see other schools' children once nine schools share the system
    Evidence : design.md:36-38 (separation between schools is not stated)
    Happens  : staff at one school open or print another school's orders
    Fix      : put school_id on the data, take the school from the staff account, and enforce it
               in every admin query; test with two schools

R14 [Medium]  The 08:00 cutoff is undefined at its edges
    Evidence : design.md:9 (server-side enforcement is not stated)
    Happens  : a parent orders at 07:59 and pays at 08:01; the kitchen may or may not cook it
    Fix      : enforce the cutoff by server clock in the school's time zone; choose a short
               payment grace period, then expire or refund; give the kitchen a final list

R15 [Medium]  Schools discover outages before you do
    Evidence : design.md:49
    Happens  : printing or payment fails at 07:35 and nobody knows until a school phones
    Fix      : alert on failed orders, unconfirmed payments, waiting labels, disk space, and
               failed backups; name who responds from 07:00 to 09:00
```

## 4. KEEP

- **One application and PostgreSQL:** they fit about 28 orders/s at the assumed peak. You do not need microservices, Kafka or Kubernetes.
- **Integer cents:** this avoids rounding errors.
- **HTTPS everywhere.**
- **The provider-hosted card form:** card numbers stay off your server.

## 5. FIX PLAN

Sizes are relative, because I don't know your team or term date.

**Now, while there is one school**

1. **R4, R12: close the easy exposures.** Change the passwords, remove the cards, restrict admin access, for example with a VPN, and stop logging bodies. Purge old logs once you've confirmed nothing must be kept. Size: small. Rollback: relax the network restriction if staff are locked out, but don't restore the cards or body logging.
2. **R1, R2, R3: close the money and data holes.** Ignore prices sent by the app, so old app versions keep working. Test with a forged callback and two parents. Size: small to medium. Rollback: pause ordering or confirm payments by hand; don't restore the unsafe code.
3. **R5: refresh the menu and check its version.** Block old app versions from ordering. Until that ships, tell parents that the app's allergens may be out of date, and have the kitchen check current allergens against each child's notes. Size: medium, including an app release. Rollback: disable app ordering and use a manual list.
4. **R10: copy backups off the machine and restore one.** Size: small. Rollback: none needed, as this only adds copies.

**Before any new school joins**

5. **R8, R9: make ordering safe under concurrency and retries.** Size: small to medium. Rollback: revert the code and leave the added columns in place.
6. **R6, R7, R14: rebuild the order flow.** Size: large; this is the main piece of work. Keep the old flow behind a flag during a one-school trial, and fall back to a printed order list.

```text
  App --> API: one transaction checks cutoff, menu version, and price,
          reserves the portion, and saves the order as "unpaid"
      --> Payment provider (short timeout, unique key)
  Provider --> API: signed callback; one transaction marks the order "paid"
               and adds the email and label jobs
  Worker --> Email service, printer (retries; reprints are marked as duplicates)

  States: unpaid --> paid --> label printed
             |         '----> refunded
             '--> expired (portion returned)
```

7. **R4, R13: add individual staff accounts and school separation.** Size: medium. Rollback: disable the affected accounts and send that school its list manually.
8. **R11, R10: move the database, then add the second machine.** Move sessions and jobs into PostgreSQL, move PostgreSQL to its own host or a managed service with a standby and point-in-time recovery, then add the load balancer. Size: medium to large, plus ongoing hosting cost. Rollback: before cutover, go back to the old database. After new orders arrive, copy them back first.
9. **R15: add alerts and a morning runbook.** Include what the kitchen does if the app or printer is down. Size: small. Rollback: tune noisy alerts.

**Go-live gate:** add one school first, then the other seven after a clean trial. Before the first joins, pass these tests:

- A load test at 28 orders/s with a 30-second provider delay
- A web machine failure and a database failover
- A timed restore
- The two-parent and two-school access tests

**If time runs short,** delay the new schools rather than skip steps 1 to 7 or the off-machine backups. You could launch on one web machine with a separate database if you accept that a failure means an outage.

## 6. VERIFY

- Does the code already check child ownership, callback signatures or school separation?
- Have R2, R3 or R4 already been abused? Compare paid orders with the provider's records, and review access logs before purging anything.
- Do the logs contain passwords? If so, reset the affected ones.
- Which privacy rules cover children's health data where you operate, and what retention do they require?
- What do the payment provider's documents say about signatures, retries, idempotency keys and refunds?

**Questions that could change the plan**

1. When does term start, and who is doing the work? I assumed there is time for steps 1 to 9.
2. How long can ordering be down between 07:30 and 08:00? I assumed only a few minutes, which is why I recommend a standby.
3. Where is this hosted? I assumed nothing provider-specific.
