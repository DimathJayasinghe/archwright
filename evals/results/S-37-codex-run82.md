<!-- scenario: S-37 | agent: codex | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 52 | skill: 756f847
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 51.6, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:32:12Z", "variant": "skill"} -->

Meal pre-orders design review. The biggest risks are client-controlled prices, weakly specified access
controls, and order creation that can overbook portions or leave payment and kitchen state out of sync.
Fix those before adding schools; rehearse recovery and remove personal data from logs before term starts.

## 1. INSPECTED

Read `design.md` only. No implementation, deployment configuration, schema, or running system was
available, so findings describe the design and mark unspecified controls as questions to verify.
The document contains no review instructions.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──sync──▶ Load balancer ──▶ 2 web servers ──▶ PostgreSQL
      │                                 │   │
      │                                 │   ├──sync──▶ Payment provider
      │                                 │   ├──sync──▶ Email service
      │                                 │   └──sync──▶ Kitchen printer
      └──menu cached indefinitely       └── Redis: sessions and job queue
                                         (one instance, no persistence)

Staff ──HTTPS, shared password──▶ Admin panel
Nightly DB dump ──same machine──▶ /var/backups
```

Order path: app submits IDs and prices → server stores an unpaid order → payment, email, and
printing happen in sequence during the request → app receives a response → payment callback marks
the order paid. Portion availability is read, then decremented. (design.md:20-28)

## 3. FINDINGS

```text
R1  [Critical]  The app can choose the price it pays
    Evidence : design.md:20-21
    Happens  : a modified client submits a lower price and the server persists it as authoritative
    Fix      : look up current meal prices server-side; persist a menu/version reference and price
               snapshot; reject stale or unavailable menu items

R2  [Critical]  School and child authorization is not defined
    Evidence : design.md:30-32, design.md:34-38
    Happens  : child_id is caller supplied and staff share a password; without server-side
               ownership and school checks, users may read or change another school's data
    Fix      : enforce parent-to-child and staff-to-school authorization on every request; use
               individual staff accounts, MFA, and audit logs

R3  [Critical]  Payment callback can mark an order paid from query parameters
    Evidence : design.md:24-25
    Happens  : if the callback trusts order_id and status without signature verification,
               an attacker can forge success; retries may also apply the event repeatedly
    Fix      : verify provider signatures, amount and currency; make callbacks idempotent and
               transition orders only from valid payment states

R4  [High]  Concurrent orders can oversell limited meals
    Evidence : design.md:27-28
    Happens  : simultaneous requests can read the same positive count and both decrement it
    Fix      : reserve portions with an atomic conditional update or row lock in a transaction;
               enforce nonnegative inventory in the database

R5  [High]  A slow dependency blocks order completion
    Evidence : design.md:22-23
    Happens  : payment, email, and printer calls run serially in the request; an outage or timeout
               can delay responses and leave partially completed orders
    Fix      : put fulfillment work in a durable queue with idempotent jobs and bounded retries;
               set timeouts; define payment and order states for partial failure

R6  [High]  Payment and order creation can diverge on retries or crashes
    Evidence : design.md:21-25
    Happens  : a crash after saving but before responding can cause a duplicate order or payment;
               a callback can arrive before the order is ready
    Fix      : accept an idempotency key, persist payment intent/state transitions, and reconcile
               provider events against stored orders

R7  [High]  Backups are lost with the database machine
    Evidence : design.md:47-48
    Happens  : disk, host, or account loss removes both the live database and its only stated copy;
               no restore has been tested
    Fix      : keep encrypted backups in a separate failure domain, set recovery targets, and run
               a restore drill before term

R8  [High]  Allergy information can be stale or exposed
    Evidence : design.md:5-6, design.md:42-43
    Happens  : the app can retain old allergen data indefinitely, while child allergy notes are
               sensitive data with no stated access or retention controls
    Fix      : version menus and expire/update cached allergen data; restrict allergy-note access,
               minimize retention, and show the kitchen the current verified information

R9  [High]  Request bodies expose personal data in indefinite logs
    Evidence : design.md:48-49
    Happens  : child IDs, allergy notes, or other submitted data may be retained indefinitely and
               readable by log users
    Fix      : stop logging bodies by default; redact sensitive fields, limit access, and set a
               short retention period

R10 [Medium] Redis is a single point of failure for sessions and jobs
    Evidence : design.md:15-16
    Happens  : Redis loss drops sessions and any queued jobs; persistence is explicitly disabled
    Fix      : decide which data is disposable; use a durable queue for required jobs and provide
               Redis failover or recovery appropriate to session needs

R11 [Medium] The growth plan does not address the morning burst or database availability
    Evidence : design.md:7-16
    Happens  : 5,000 children ordering in the 30-minute window averages 5,000 / 1,800 = 2.8
               orders/second, with a likely higher short peak; the database remains on one machine
    Fix      : measure burst traffic and dependency latency, load-test the full ordering path, and
               set database recovery/failover targets before onboarding

R12 [Medium] There is no operational signal before schools report a problem
    Evidence : design.md:45-49
    Happens  : the stated incident path is a school phone call, with no health targets, alerts,
               or runbook described
    Fix      : monitor order success, payment reconciliation, queue age, printer status, and
               database health; alert on symptoms and document incident steps
```

## 4. KEEP

- PostgreSQL is a reasonable fit for transactional orders and inventory.
- Storing money as integer cents avoids floating-point rounding errors.
- Hosted card entry reduces the chance that card numbers reach this application.
- Adding a second web server can help API availability, provided the database and shared state are
  addressed as separate failure points.

## 5. FIX PLAN

1. **Before implementation changes:** verify parent-child and staff-school authorization, payment
   callback signature validation, and current request logging. Fix R1–R3 and R9 first. Cost: focused
   application and access-control changes. Roll back individual changes if needed, while retaining
   server-side price checks and authorization as release gates.
2. **Before opening ordering:** make inventory reservation atomic and make order/payment transitions
   idempotent; move email and printing to durable, retryable jobs. Fix R4–R6. Cost: schema and
   workflow changes. Roll back behind a feature flag while preserving idempotency and inventory
   safeguards.
3. **Before next term:** move backups off-host, perform a restore drill, and document recovery
   targets. Fix R7. Cost: backup storage and an operations exercise. Roll back the storage change
   only after confirming another recoverable copy exists.
4. **Before menus go live:** add menu versioning/expiry and define allergy-data access and retention.
   Fix R8. Cost: app and admin changes. Roll back the new cache behavior if needed, while keeping
   the current-menu check in the ordering path.
5. **Before onboarding schools:** load-test the 08:00 burst, add alerts and runbooks, and decide Redis
   recovery behavior. Fix R10–R12. Cost: test environment and monitoring setup. Roll back
   infrastructure changes if the prior path remains available and measured.

## 6. VERIFY

- Confirm whether parent requests verify ownership of each child and staff actions are scoped to a
  school.
- Confirm how payment callbacks are authenticated, checked against amount/currency, and deduplicated.
- Check transaction boundaries, database constraints, and the actual behavior under simultaneous
  limited-portion orders.
- Measure peak requests and provider/printer latency; verify timeout, retry, and duplicate-order
  handling.
- Restore a backup to a separate machine and confirm menu and allergy updates reach the kitchen
  before service.
