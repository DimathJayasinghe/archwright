<!-- scenario: S-37 | agent: claude | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 52 | skill: 011ba06
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 52.5, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:34:02Z", "variant": "skill"} -->

Mode: Review (standard depth).

**The design should not take on eight more schools as written.** Anyone can mark an order paid, parents can set their own prices and read other children's orders, and the app can show outdated allergens indefinitely. Fix those first, some of them today, because the current 400 children are already exposed. The basic shape (one application, one PostgreSQL) is right, and load isn't the main problem.

## 1. INSPECTED

I read `design.md` (57 lines) and nothing else: no code, configuration or running system. Findings describe the design as written, and gaps in the document are marked "inferred".

## 2. AS-IS ARCHITECTURE

```text
Parent app (menu cached forever: R5)
   │ HTTPS, sync: child id, meal ids, prices (R2, R3)
   ▼
Machine 1 (single point of failure: R6, R11)
│ API, admin panel (R4), background jobs
│ PostgreSQL, nightly dumps (R6), request logs (R12)
   ├── sync ──▶ 1. Payment provider ─┐
   ├── sync ──▶ 2. Email service     │ all inside the parent's request (R7)
   ├── sync ──▶ 3. Kitchen printer   │ label printed before payment (R8)
   ├── TCP ───▶ Redis: sessions and job queue, no persistence (R13)
   ▲                                 │
   └── /paid?order_id=..&status=ok ◀─┘ async callback, no verification described (R1)

Planned: load balancer in front of machine 1 and a second machine (R11)
```

**Ordering:** save as "unpaid", call payment, send email, print label, answer the app. A callback marks the order "paid" later.

**Load at nine schools**, assuming one order per child, all placed in the 30-minute window:

```text
Average        : 5,000 orders / 1,800 s = 2.8 orders/s
Peak (assume 5x): 2.8 x 5 = 14 orders/s
Provider hangs : 2.8 orders/s x 30 s wait (assumed) = 84 requests stuck at once
```

One database should handle 14 orders/s easily. The risk is waiting on other systems during the rush, so more servers won't fix it.

## 3. FINDINGS

R5 is rated Critical because it can cause physical harm.

```text
R1  [Critical]  Anyone can mark an order as paid
    Evidence : design.md:24-25
    Happens  : a parent opens /paid?order_id=123&status=ok and gets a free lunch
    Fix      : verify the provider's signature, or ask its API for the payment status; check amount
               and order id; ignore repeats; reconcile daily to catch missed callbacks

R2  [Critical]  The parent's app decides the price
    Evidence : design.md:20-21
    Happens  : a modified request orders a meal for 1 cent and the server accepts it
    Fix      : accept only meal ids; look up prices on the server and store them on the order

R3  [Critical]  A logged-in parent can read other children's orders
    Evidence : design.md:32 (login is the only check described)
    Happens  : changing child_id returns a stranger's orders; ordering for them may work too
    Fix      : check the parent-child link on every read and write; answer 404 otherwise

R4  [Critical]  One shared, printed password opens the admin panel from anywhere
    Evidence : design.md:36-38
    Happens  : anyone who sees the card, or any ex-employee, can read names and allergy notes from
               home; nobody can tell who did what
    Fix      : change passwords and remove cards now; then individual accounts with a second
               factor, roles, an access log, and data limited to the user's own school

R5  [Critical]  The app can show outdated allergens indefinitely
    Evidence : design.md:42-43
    Happens  : a recipe gains nuts, but the parent still sees the old list and orders it
    Fix      : fetch the current menu version at ordering; the server rejects an old version and
               asks for confirmation; warn on conflicts; notify parents if a menu changes later

R6  [High]  Losing one disk loses the database and every backup
    Evidence : design.md:47-48
    Happens  : all orders and payment records are gone; even a good dump is up to 24 hours old,
               and no restore has been tried
    Fix      : encrypted off-machine backups in a separate account, point-in-time recovery, and a
               timed restore test

R7  [High]  A slow payment, email or printer service blocks ordering
    Evidence : design.md:22-23
    Happens  : at 07:50 a printer goes offline; requests pile up; parents retry and may create
               duplicate orders and charges
    Fix      : queue email and labels; put a short timeout on the payment call; send a unique key
               with each order so a retry returns the same order

R8  [High]  Labels can be wrong: printed before payment and before the 08:00 close
    Evidence : design.md:21-25
    Happens  : unpaid orders reach the kitchen; an allergy note edited after ordering is not on
               the printed label
    Fix      : print paid orders after closing, using current allergy notes; reprint on changes;
               show staff any label that failed to print

R9  [High]  Limited meals can be oversold
    Evidence : design.md:27-28
    Happens  : two parents both read "1 left", and both orders are saved
    Fix      : in the order's transaction, decrement only where remaining > 0, and reject if no
               row changed; release portions held by unpaid orders after a time limit

R10 [Medium]  The 08:00 deadline has no stated rules
    Evidence : inferred: design.md:9 gives the time but not how it is enforced
    Happens  : a payment confirmed at 08:01 is neither clearly accepted nor refunded
    Fix      : enforce it by server clock in the school's time zone; define late payments,
               cancellations and refunds

R11 [High]  The second machine does not remove the single point of failure
    Evidence : design.md:13-15
    Happens  : machine 1 still holds the only database, so losing it stops all nine schools; if
               both machines run scheduled jobs, those jobs run twice
    Fix      : move PostgreSQL off the web machines, with a standby; run each job only once

R12 [High]  Logs keep children's data forever
    Evidence : design.md:48-49
    Happens  : allergy notes, and probably login passwords, sit in plain text; the logs also grow
               until they fill the disk PostgreSQL uses
    Fix      : stop logging bodies; purge old logs after checking legal duties; set a retention
               period; log ids and outcomes only

R13 [High]  A Redis restart loses queued jobs and logs everyone out
    Evidence : design.md:15-16
    Happens  : at 07:45 all parents must log in again; once R7 is fixed, labels would vanish too
    Fix      : keep jobs in a PostgreSQL table, written in the same transaction as the order

R14 [Medium]  Schools are the monitoring system
    Evidence : design.md:49
    Happens  : a failure at 07:35 may be noticed only when lunches are missing
    Fix      : alert on failed orders, payments without a match, unprinted labels, failed backups
               and disk space; give kitchens a printable order list as a fallback
```

## 4. KEEP

- **One application and PostgreSQL.** They suit this load. You don't need microservices, Kafka or sharding.
- **Integer cents, HTTPS, and the provider-hosted card form.** The form keeps card numbers off your server.
- **Saving the order before calling the payment provider.** This leaves a record if the call fails.

## 5. FIX PLAN

**Now, for the existing school**

| Step | Fixes | Cost | Rollback |
| - | - | - | - |
| 1. Change admin passwords, remove cards, restrict remote access | R4 (partly) | Small; staff may lose home access for a while | Restore remote access, not the old password |
| 2. Stop logging request bodies | R12 (partly) | Small; less debugging detail | Log selected safe fields |
| 3. Copy backups off the machine and test a restore | R6 (partly) | Small; storage fee | None needed; it only adds copies |
| 4. Verify callbacks, set prices on the server, check child ownership | R1, R2, R3 | Small to medium code change | Fix forward; reverting reopens the holes |

**Before any new school joins**

| Step | Fixes | Cost | Rollback |
| - | - | - | - |
| 5. Check menu version and allergens at ordering | R5 | Server and app release; old app versions must update | Turn off app menu caching |
| 6. Make portion updates atomic, add order keys, define deadline rules | R9, R10, R7 (partly) | Medium; needs a refund policy | Revert code; keep the added columns |
| 7. Move email and labels to a PostgreSQL job table; print after closing | R7, R8, R13 | Medium; kitchens get labels later | Print manually from the order list |
| 8. Add individual staff accounts and per-school access | R4 | Medium; staff onboarding | Fix forward; don't return to shared passwords |
| 9. Move PostgreSQL to a managed service with a standby and point-in-time recovery | R6, R11 | Highest running cost, plus a short planned outage | Old database until new writes begin; then copy data back |
| 10. Add alerts and a kitchen fallback; load-test at 14 orders/s with a hung printer | R14, checks R7 | Small to medium | Adjust noisy alerts |

Then add **one school first**, watch several lunch services, and bring in the rest in groups. If time runs short, delay schools rather than skip steps 1–8. Launching without the standby in step 9 is a possible accepted risk, but only with tested off-machine backups and the kitchen fallback. The second web server can wait: it adds little while the database is a single point of failure.

## 6. VERIFY

- **Existing controls:** does the code already check signatures, prices or child ownership without the document saying so?
- **Past abuse:** do "paid" orders and amounts match the provider's records?
- **Log contents:** do the logs contain passwords or session tokens? If so, reset them.
- **School separation:** can one school's staff see another school's children?
- **Printers:** how does the server reach each kitchen's printer, and is any printer exposed to the internet?
- **Privacy duties:** which rules apply to children's health data where you operate? Ask someone qualified about consent, retention and deletion.

Three answers could change the plan:
1. **When does term start?** I assumed the date is fixed but schools can join in stages.
2. **Where is this hosted?** I assumed a managed PostgreSQL service is available.
3. **Can kitchens wait until 08:00 for labels?** I assumed yes. If not, print on payment and reprint after any change.
