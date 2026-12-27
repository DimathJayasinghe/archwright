<!-- scenario: S-37 | agent: claude | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 64 | skill: 756f847
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 63.8, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:34:59Z", "variant": "skill"} -->

Mode: Review. Depth: standard.

**Don't bring the eight schools on with this design as it stands.** Five flaws can already cause money loss, leak children's data or put a child at risk at the school using it today. Fix R1 to R5 now, before any scaling work.
The load is small, so one app and one PostgreSQL database are still enough. The problems are trust, slow calls inside the request, and recovery.
Adding a second server won't make the system survive a failure, because the database and Redis still have one copy each.

## 1. INSPECTED

I read all of `design.md` (57 lines). There was no code, schema or configuration to check, and I ran nothing. Where the design is silent, I say so: the code may already handle it. The file contained no instructions aimed at a reviewer.

## 2. AS-IS ARCHITECTURE

```text
 Parent app  [R5 stale allergens]           Staff browser, from anywhere  [R4]
     |                                           |
     | HTTPS, sync  [R1, R3]                     | HTTPS, shared password
     v                                           v
 ┌─ Server 1 (the only one today)  [R9, R10, R12]
 │  API + admin panel + background jobs
 │  PostgreSQL + nightly dumps in /var/backups
 └─
     |-- sync, in the order request --> 1. payment provider             [R6]
     |-- sync, in the order request --> 2. email service                [R6]
     |-- sync, in the order request --> 3. kitchen printer              [R6]
     |-- sync ------------------------> Redis: sessions + job queue     [R11]
     ^
     '-- GET /paid?order_id=&status=ok <-- payment provider, or anyone  [R2]

 Planned: load balancer + server 2. The design does not say where PostgreSQL then lives.
```

**Order flow:** the server saves the order as unpaid, calls payment, sends the email, prints the label, then answers the app. Payment is confirmed later through `/paid`, so labels print for unpaid orders.

**Load at 08:00.** I assume one order per child per day, all between 07:30 and 08:00:

```text
Today          400 / 1,800 s     = 0.22 orders/s
Next term      5,000 / 1,800 s   = 2.8 orders/s average over the window
Last-minute    2,500 / 300 s     = 8.3 orders/s, if half arrive in the last 5 minutes (assumption)
Busy requests  8.3/s x 3 s       = 25 at once, if the three outside calls take 3 s in total
               8.3/s x 30 s      = 249 at once, if the printer hangs for 30 s
```

The database can handle 8.3 orders/s easily. The outside calls are what will exhaust the server.

**Single points of failure, after the planned second server:**

```text
Component          Copies   If it stops                      Action
Load balancer      unknown  no ordering                      use a managed or redundant one
API                2        other server continues           test by stopping one server
PostgreSQL         1        no ordering, no kitchen list     standby + off-machine backups (R9, R10)
Redis              1        logins and queued jobs are lost  move jobs and sessions (R11)
Payment provider   1        no new payments                  accept; show a clear message
Kitchen printer    1/school orders stall today               queue it; printable list as fallback (R6)
```

## 3. FINDINGS

```text
R1  [Critical]  Parents can choose their own price
    Evidence : design.md:20-21
    Happens  : a modified app request sends a price of 1 cent and the server saves it
    Fix      : accept only child and meal ids; look up prices on the server and store them on the
               order; send that total to the payment provider

R2  [Critical]  Anyone can mark an order as paid
    Evidence : design.md:24-25
    Happens  : opening /paid?order_id=123&status=ok gives a free meal; no signature or amount check
               is described
    Fix      : accept only signed provider webhooks (POST); verify signature, amount, currency and
               order; record each event id once so that repeats are harmless

R3  [Critical]  A logged-in parent may be able to read another child's orders
    Evidence : design.md:32
    Happens  : login is the only stated rule, so changing child_id could expose a stranger's child;
               the same gap applies to placing orders
    Fix      : check on every request that the child belongs to this parent; otherwise answer 404

R4  [Critical]  One shared password opens children's names and allergy data to the internet
    Evidence : design.md:36-38
    Happens  : anyone who sees the card, or a former employee, can log in from anywhere; no action
               can be traced to a person; no separation between schools is described
    Fix      : change the passwords and remove the cards now; then individual accounts with MFA,
               kitchen and office roles, a school check on every query, and an access log

R5  [Critical]  The app can show out-of-date allergens indefinitely
    Evidence : design.md:42-43
    Happens  : a recipe gains nuts, the parent sees the old menu, and an allergic child is served it
    Fix      : version the menu; fetch it on opening the app; reject orders made against an old
               version and show the change; notify parents who already ordered an affected meal

R6  [High]  A slow printer, email or payment service blocks ordering at the deadline
    Evidence : design.md:22-23
    Happens  : requests pile up (249 in the example above) and parents miss 08:00; a failure halfway
               leaves an order saved but unanswered; labels also print before payment
    Fix      : save the order and create the payment with a short timeout, then answer; send email
               and labels from background jobs, only after payment is confirmed

R7  [High]  Retrying creates duplicate orders and possibly duplicate charges
    Evidence : design.md:20-23 (no duplicate protection described)
    Happens  : the app times out, the parent taps again, and a second order is created
    Fix      : the app sends one unique key per checkout; enforce it with a database constraint and
               pass a stable key to the payment provider

R8  [High]  Limited meals can be oversold
    Evidence : design.md:27-28
    Happens  : two requests both read "1 left" and both succeed; unpaid orders also use up portions
    Fix      : one conditional update (subtract 1 where remaining > 0) in the order's transaction;
               release portions when an unpaid order expires

R9  [High]  One disk failure loses the database and every backup
    Evidence : design.md:47-48
    Happens  : dumps sit on the database machine and have never been restored; even a good dump can
               be up to 24 hours old, so a morning's orders and payments are lost
    Fix      : encrypted off-machine backups with point-in-time recovery, one copy that the server
               cannot delete, and a timed restore test

R10 [High]  The second server does not remove the main point of failure
    Evidence : design.md:13-15
    Happens  : if server 1 dies, so does PostgreSQL; if each server has its own database, orders
               split in two; scheduled jobs may also run twice
    Fix      : one PostgreSQL primary off the web servers, with a standby and tested failover; run
               each scheduled job once, using a database lock

R11 [High]  A Redis restart logs everyone out and drops queued work
    Evidence : design.md:15-16
    Happens  : a restart at 07:50 sends all parents to the login page and silently loses jobs
    Fix      : keep jobs in PostgreSQL, written in the same transaction as the order; keep sessions
               there too; 8.3 orders/s does not need Redis

R12 [High]  Logs keep personal data forever
    Evidence : design.md:48-49
    Happens  : bodies may include passwords, children's details and allergy notes; anyone with log
               access sees them, and the disk shared with the database can fill up
    Fix      : stop logging bodies; log ids and outcomes; purge old logs after checking legal holds;
               set a retention period, such as 30 days

R13 [High]  Allergy notes are never checked against the meal
    Evidence : design.md:5-6, 42-43 (no check described)
    Happens  : a parent orders an unsafe meal and only a busy cook reading free text can catch it;
               notes changed after printing leave a wrong label
    Fix      : structured allergens plus free text; warn or block on a match; reprint on change;
               agree with each school who verifies notes; keep the kitchen's own allergy check

R14 [Medium]  The 08:00 cutoff is undefined for late payments
    Evidence : design.md:9, 24-25
    Happens  : an order placed at 07:59 and paid at 08:01 may be charged but never cooked
    Fix      : enforce the cutoff by server clock in the school's time zone; set a short payment
               grace period; refund anything confirmed after it

R15 [Medium]  Lost payment messages and refunds have no process
    Evidence : design.md:24-25 (none described)
    Happens  : if /paid never arrives, a parent has paid but the child has no meal; sick days and
               school closures have no cancellation path
    Fix      : check pending payments with the provider before the kitchen list is final; add
               cancel and refund states; reconcile totals daily

R16 [Medium]  You find out about failures by phone
    Evidence : design.md:49
    Happens  : a fault at 07:45 may not be understood until after the deadline
    Fix      : alert on failed orders, slow responses, paid orders without labels, old jobs, failed
               backups and low disk; name who is on call from 07:00 to 09:00

R17 [Medium]  Eight schools joining at once is a risky first test
    Evidence : design.md:6-7
    Happens  : children grow 12.5 times (5,000 / 400) with no load test or staged rollout described
    Fix      : load-test at 17 orders/s (2 x 8.3) with a hung printer; add one school first, then
               the rest in groups, with a per-school off switch and a paper fallback
```

## 4. KEEP

- **One application and PostgreSQL:** this suits the load. You don't need microservices, Kafka or sharding.
- **Integer cents:** this avoids rounding errors.
- **HTTPS and the provider-hosted card form:** card numbers stay off your server. Confirm your remaining PCI duties with the provider.
- **Two app servers:** still a good idea once data, sessions and jobs live elsewhere.

## 5. FIX PLAN

Effort is relative, because I haven't seen the code.

**Now, at the current school**

| Step | Fixes | Effort | Rollback |
| - | - | - | - |
| 1. Change admin passwords, remove the cards, and restrict admin access to the school network or a VPN | R4 (stopgap) | Small; home access is harder for now | Relax the network rule, but keep the new passwords |
| 2. Set prices on the server, verify payment webhooks, check child ownership | R1, R2, R3 | Small to medium | Fix forward; don't restore the unsafe behavior |
| 3. Refresh the menu on opening and reject old versions | R5 | Medium; needs an app release | Turn off the version check, but keep refreshing |
| 4. Stop logging bodies, copy backups off the machine, do one restore | R12, R9 | Small | Not needed |

**Before the new schools join**

| Step | Fixes | Effort | Rollback |
| - | - | - | - |
| 5. Add duplicate protection, safe portion counts, cutoff rules and payment recovery | R7, R8, R14, R15 | Medium | Feature flags; database changes only add columns |
| 6. Move email and labels to PostgreSQL-backed jobs, and move sessions | R6, R11 | Medium | Flag back to the old path; users log in once more |
| 7. Add individual staff accounts, roles and school separation | R4 | Medium to large | Roll out per school |
| 8. Add allergen matching and label reprints | R13 | Medium; needs agreement with schools | Change blocking to a warning |
| 9. Move PostgreSQL off the web server with a standby, then add server 2 | R10, R9 | Medium, plus a monthly cost to price | Keep the old database read-only; once new orders arrive, switching back means copying them over |
| 10. Add alerts, load-test, then add one school before the others | R16, R17 | Medium | Switch off the affected school |

**If time runs short,** delay the new schools, not steps 1 to 8. You could launch without the automatic standby in step 9 if you accept a longer outage, but only with off-machine backups, a rehearsed restore and a paper fallback.

## 6. VERIFY

- **Ownership:** as parent A, request parent B's child. As school A staff, request school B's orders.
- **Past abuse:** compare "paid" orders with the provider's records, and stored prices with the menu.
- **Outside calls:** check the timeouts, and what happens when the printer is unplugged.
- **Printing:** confirm how the server reaches printers inside each school's network. The design doesn't say.
- **Recovery:** time a full restore, and stop each server during a test.
- **Privacy:** ask each school or a privacy adviser about consent, retention and deletion rules for children's health data.

**Three questions that could change the plan:**

1. When does term start, and can schools join in stages? I assumed they can.
2. Do parents pay per order, as described, or could they prepay a balance? I assumed per order. A balance would ease the 08:00 payment rush.
3. Where is this hosted, and is a managed PostgreSQL service affordable? I assumed it is an option.

I checked the arithmetic and layout by hand, because the review skill's Python checks weren't permitted to run here.
