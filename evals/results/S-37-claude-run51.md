<!-- scenario: S-37 | agent: claude | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 91 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 91.3, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:41:42Z", "variant": "skill"} -->

Mode: Review. Depth: standard.

**Don't bring in the eight new schools on this design as written.** Five flaws can already harm a child, expose children's data, or lose money at the school using it today, so fix those first.
Then fix the ordering path and recovery (R6 to R14), because all nine schools will order in the same half hour before 08:00.
The basic shape (one application, one PostgreSQL database) is right for 5,000 children. You don't need microservices or a bigger platform.

## 1. INSPECTED

I read `design.md`, the only description of the system I had. I saw no application code or configuration and ran nothing. Some gaps below may already be handled in the code.

Load, assuming every child orders once a day:

```text
Today, average      400 / 1,800 s   = 0.22 orders/s
Next term, average  5,000 / 1,800 s = 2.8 orders/s
Next term, peak     2,500 / 300 s   = 8.3 orders/s  (assumes half arrive in the last 5 minutes)
Requests in flight  8.3 x 3 s       = 25            (assumes 3 s for payment + email + printer)
If one call hangs   8.3 x 30 s      = 249           (assumes a 30 s stall)
```

PostgreSQL should handle 8 orders per second easily. The risk is requests waiting on outside services.

## 2. AS-IS ARCHITECTURE

```text
  Parent app (cached menu: R5)          Kitchen and office staff (R4)
       │ HTTPS, sync                         │ HTTPS, sync
       ▼                                     ▼
  ┃ Web server: API + admin + jobs    R2, R3, R7, R8, R10, R11, R13
       │
       ├── SQL, sync ─────────▶ PostgreSQL, same machine      R9, R10
       ├── sync ──────────────▶ Redis: sessions + job queue   R12
       ├── sync, in request ──▶ Payment provider              R6
       ├── sync, in request ──▶ Email service                 R6
       └── sync, in request ──▶ Kitchen printer               R6, R14

  Payment provider ── /paid?order_id=...&status=ok ──▶ Web server    R1, R15
```

Order flow: the app sends prices, and the server saves the order as unpaid. It then calls payment, email, and the printer in turn before answering. A later callback marks the order paid.

## 3. FINDINGS

```text
R1  [Critical]  Anyone may be able to mark an order as paid
    Evidence : design.md:24-25
    Happens  : no signature or amount check is described, so calling /paid with an order id and
               status=ok would give a free lunch
    Fix      : verify the provider's signature; match amount, currency, and payment id to the
               order; make repeated callbacks harmless

R2  [Critical]  The app sets the price
    Evidence : design.md:20-21
    Happens  : a modified request orders any meal for 1 cent, and the server stores that price
    Fix      : accept meal ids only; look up prices on the server and save them on the order

R3  [Critical]  A logged-in parent may be able to read any child's orders
    Evidence : design.md:32
    Happens  : login is the only check described; changing child_id could show another child
    Fix      : check that the parent is linked to the child, when reading and when ordering;
               answer 404 otherwise

R4  [Critical]  One shared password, on a card, opens the admin panel from anywhere
    Evidence : design.md:36-38
    Happens  : anyone who sees the card can read names and allergy notes from home; former staff
               keep access, and nobody can tell who did what
    Fix      : one account per person, with multi-factor login, roles, and login rate limits;
               limit every admin query to that person's school

R5  [Critical]  Parents can order from out-of-date allergen information
    Evidence : design.md:42-43
    Happens  : a recipe gains nuts, the app still shows the old list, and an allergic child is
               served the meal
    Fix      : version the menu and fetch it on opening; reject orders made on an old version;
               warn when a meal conflicts with the child's recorded allergens (this needs a
               structured allergen list as well as free text)

R6  [High]  A slow email service or printer stops ordering
    Evidence : design.md:22-23
    Happens  : all three calls run inside the request; one 30 s stall leaves about 249 requests
               waiting just before the deadline
    Fix      : keep only the payment-session call in the request, with a short timeout; save
               email and print jobs in PostgreSQL with the order change (transactional outbox);
               a worker sends them with limited retries

R7  [High]  A retry can create a second order and a second charge
    Evidence : design.md:20-23
    Happens  : the app times out, the parent taps again, and nothing described detects the repeat
    Fix      : send one idempotency key per order; a unique constraint returns the first result;
               pass the key to the payment provider if it supports one

R8  [High]  Limited meals can be oversold
    Evidence : design.md:27-28
    Happens  : two requests both read 1 and both write 0, so two children get one portion
    Fix      : in the order transaction, subtract one only where remaining > 0; if no row
               changes, it is sold out; release portions held by orders that stay unpaid

R9  [High]  Losing the machine loses the database and every backup
    Evidence : design.md:47-48
    Happens  : dumps sit beside the database and no restore has been needed or described; a good
               dump can still be a day old, so a failure at 08:05 loses that morning's orders
    Fix      : archive the database log continuously to encrypted storage in a separate account,
               for point-in-time recovery; rehearse a restore and time it

R10 [High]  The second machine may not remove the single point of failure
    Evidence : design.md:13-15
    Happens  : if the database stays on machine one, losing it still stops every school; if each
               machine runs its own PostgreSQL, orders split across two databases
    Fix      : move PostgreSQL off the web machines, preferably to a managed service with a
               standby; point both web servers at it

R11 [High]  The second machine may run every scheduled job twice
    Evidence : design.md:13-15
    Happens  : the web server also runs the background jobs, so a copy of it repeats them
    Fix      : run the scheduler in one place, or take a database lock for each run; make jobs
               safe to repeat

R12 [High]  A Redis restart logs everyone out and drops queued jobs
    Evidence : design.md:15-16
    Happens  : persistence is off; a restart at 07:50 makes all parents log in again and loses
               any waiting work
    Fix      : keep jobs and sessions in PostgreSQL; this load does not need Redis

R13 [High]  Children's health data can build up in the logs forever
    Evidence : design.md:48-49
    Happens  : request bodies can include allergy notes and login passwords; anyone with log
               access can read them, and deleting a record leaves the logged copy
    Fix      : stop logging bodies; log request id, route, status, and duration; purge old logs
               and set a retention period

R14 [High]  Labels print before payment and can carry old allergy notes
    Evidence : design.md:22-25, design.md:43
    Happens  : the kitchen may make unpaid meals; if a parent corrects an allergy after ordering,
               the printed label still shows the old note
    Fix      : print after payment is confirmed and ordering has closed, using current notes;
               flag later changes to the kitchen; provide a downloadable list if printing fails

R15 [Medium]  A lost payment callback leaves a paid order marked unpaid
    Evidence : design.md:24-25
    Happens  : the parent is charged, but the order still shows as unpaid
    Fix      : before the kitchen list is final, ask the provider about every unpaid order; show
               staff the unresolved ones

R16 [Medium]  The 08:00 deadline has no stated rule
    Evidence : design.md:9
    Happens  : it is unclear whether the server enforces it, or what happens to a payment started
               at 07:59 and confirmed at 08:01
    Fix      : use the server clock in the school's time zone; allow a short payment grace period
               for orders placed before 08:00, then cancel or refund

R17 [Medium]  Schools are the monitoring system
    Evidence : design.md:49
    Happens  : a failure at 07:40 is reported by phone, with 20 minutes or less left to fix it
    Fix      : alert on failed orders, slow responses, old unsent jobs, unpaid orders, printer
               errors, and missed backups; name who is on call from 07:00 to 08:30
```

**Single points of failure**

```text
Component          Copies   SPOF?  Fix or accepted risk
Web server         1        yes    second machine, once R10 to R12 are done
PostgreSQL         1        yes    managed standby (R10)
Redis              1        yes    remove it (R12)
Load balancer      planned  yes    use a managed one, or it becomes a new single point
Payment provider   1        yes    accept; show a clear error and agree a manual fallback
Kitchen printer    1        yes    downloadable list (R14)
Email service      1        yes    after R6, an outage only delays emails
```

## 4. KEEP

- **One application:** it is cheap, easy to understand, and enough for about 8 orders per second.
- **PostgreSQL for orders and payments:** its transactions and constraints are what fix R7 and R8.
- **Integer cents:** this avoids rounding errors.
- **HTTPS everywhere:** keep it for all traffic.
- **Card form hosted by the provider:** card numbers stay off your server.

## 5. FIX PLAN

Sizes are relative because I haven't seen the code.

**Now, for the school already live**

1. **R4, R9, R13 (stopgaps).** Change the admin password, remove the card, and restrict admin access by network or VPN. Stop logging request bodies, and copy encrypted backups off the machine.
   - Cost: small, but working from home becomes less convenient.
   - Rollback: loosen the network rule if it blocks staff. Keep body logging off.
2. **R1, R2, R3.** Verify callbacks, set prices on the server, and check that the parent is linked to the child.
   - Cost: small to medium.
   - Rollback: redeploy the previous version, but pause ordering because that version is exploitable.
3. **R5.** Fetch the current menu and reject orders made on old versions. Until parents have the new app, the kitchen should confirm allergens directly with affected families.
   - Cost: medium, including an app release.
   - Rollback: turn off the version check with a flag and return to the manual checks.

**Before any new school joins**

4. **R7, R8, R16.** Add idempotency keys, the safe portion update, and the deadline rule.
   - Cost: medium.
   - Rollback: revert the code and leave the new columns in place.
5. **R6, R12, R14, R15.** Add the outbox and worker, move sessions, print after payment, and check unpaid orders.
   - Cost: large. This is the main rework.
   - Rollback: a flag per school returns it to the old path.
6. **R9, R10, R11.** Move PostgreSQL, rehearse a restore, then add the second web server.
   - Cost: medium, plus a higher monthly bill.
   - Rollback: switch back to the old database before reopening orders. After that, new orders must be copied back first.
7. **R4, R17.** Give staff their own accounts, limited to their school, and add alerts.
   - Cost: medium, plus staff onboarding.
   - Rollback: go back to the network restriction from step 1.

**Opening the new schools**

8. **Test.** Run 17 orders per second (2 x 8.3) with email and the printer deliberately stalled, and stop one web server partway through. Confirm that staff at one school cannot see another school's data.
   - Cost: small to medium.
   - Rollback: none needed if you use a test environment.
9. **Roll out in stages.** Add one new school, then the rest in small groups after several clean mornings.
   - Cost: some schools start later.
   - Rollback: that school returns to its current ordering process.

If time runs short, **delay schools rather than skip fixes**. The one part you could defer is the standby database in step 6, if you accept that a database failure stops ordering until a restore finishes.

## 6. VERIFY

- **Existing checks:** does the code already verify callback signatures, prices, or the parent-child link? If so, R1 to R3 may only be gaps in the document.
- **Past abuse:** compare orders marked paid with the provider's records, and stored prices with the menu.
- **Second machine:** will it run its own PostgreSQL and jobs, and where does Redis run?
- **Printers:** how does the server reach a printer inside a school, and will that work at eight more sites?
- **Privacy law:** which rules cover children's health data where you operate? Get advice on consent, retention, and whether the shared password or the logs need reporting.

Three answers could change the plan:

1. When does term start, and can schools join in stages? I assumed they can.
2. Which hosting provider do you use? I assumed a managed PostgreSQL service is available.
3. Must an order be paid before the meal is made? I assumed yes. If schools feed children with unpaid orders, R14 needs an exception.
