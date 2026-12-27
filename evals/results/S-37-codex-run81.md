<!-- scenario: S-37 | agent: codex | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 50 | skill: d7a1b19+dirty
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 50.4, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "d7a1b19+dirty", "timestamp_utc": "2026-12-27T03:10:43Z", "variant": "skill"} -->

Meal pre-orders: architecture review — standard depth.  
The design has data integrity, privacy, and availability risks that are likely to surface as nine schools join.  
Fix payment validation, access control, and order reliability before the next term; prove backup recovery before relying on it.

## 1. INSPECTED

Read `design.md` only. No application code, deployment configuration, or running system was available, so findings describe the design as written. Where behavior is unspecified, I’ve marked the risk as inferred.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──sync──▶ Load balancer ──sync──▶ Web server(s)
     │                                        │   │   │
     │                                        │   │   └──▶ Printer
     │                                        │   └──────▶ Email service
     │                                        ├──────────▶ Payment provider
     │                                        ├──────────▶ Redis
     │                                        └──────────▶ PostgreSQL
     │
     └──login──▶ Web server ──session──▶ Redis

Payment provider ──callback──▶ Web server ──write──▶ PostgreSQL
Web server ──nightly dump──▶ /var/backups on same machine
```

Observed: one web server currently runs the API, admin panel, and jobs; a second is planned. PostgreSQL is on the same machine, while Redis holds sessions and the job queue [design.md:13-16]. The order request synchronously calls payment, email, and the kitchen printer [design.md:20-25].

## 3. FINDINGS

```text
R1  [Critical]  Order reads do not specify child ownership checks
    Evidence : design.md:30-32
    Happens  : a logged-in parent may be able to change child_id and view another
               family's orders; the design requires login but does not specify
               authorization against the child's school or parent
    Fix      : enforce parent-child-school access on every order read and write;
               deny by default and test cross-family access

R2  [High]  Payment callback is easy to forge or replay
    Evidence : design.md:24-25
    Happens  : the callback is described as query parameters with no signature,
               authenticated provider identity, amount check, or replay handling;
               an unauthorized or repeated request could mark an order paid
    Fix      : verify the provider's signed event, amount, currency, and order state;
               make event handling idempotent and reject invalid transitions

R3  [High]  Client controls the stored meal price
    Evidence : design.md:20-22
    Happens  : a modified app can submit a lower price; the server stores that
               price before calling the payment provider
    Fix      : accept meal IDs and quantities only; load current server-side prices,
               calculate the total, and persist an immutable price snapshot

R4  [High]  Limited portions can oversell under concurrent orders
    Evidence : design.md:27-28
    Happens  : two requests can both read a positive remaining count before either
               writes the decrement
    Fix      : reserve stock in a transaction using a conditional update or row lock;
               confirm the reservation only through a defined payment state flow

R5  [High]  One slow dependency can stall ordering
    Evidence : design.md:22-23
    Happens  : payment, email, and printer calls are serial in the request; a timeout
               or outage can consume web workers and leave an order partly processed
    Fix      : keep order and stock changes transactional; move email and printing to
               durable jobs, use bounded timeouts, and reconcile payment asynchronously

R6  [High]  Database recovery is not independent or proven
    Evidence : design.md:13-14, 47-48
    Happens  : the database and its dump are on the same machine; machine loss can
               remove both, and no restore has been tested
    Fix      : keep encrypted backups in a separate failure domain, define RPO/RTO,
               and complete a restore drill before term starts

R7  [High]  Shared staff password prevents accountable access control
    Evidence : design.md:34-38
    Happens  : a leaked kitchen card grants broad access, and staff actions cannot
               be reliably attributed to an individual
    Fix      : give staff individual accounts, school-scoped roles, MFA, and prompt
               revocation; review access before each term

R8  [High]  Allergy data can leak through request-body logs
    Evidence : design.md:43, 48-49
    Happens  : allergy notes are sensitive child data; logging all request bodies
               indefinitely spreads that data to log readers and backups
    Fix      : stop logging bodies, redact existing logs under a retention policy,
               restrict access, and keep only purpose-limited audit events

R9  [Medium]  Redis loss can affect sessions and queued work
    Evidence : design.md:15-16
    Happens  : persistence is disabled while Redis holds both sessions and the job
               queue; restart can log users out and may lose pending work
    Fix      : move jobs to durable storage or enable tested recovery; treat sessions
               as disposable and verify queue loss cannot lose labels or emails

R10 [Medium]  Menu and allergen information can remain stale indefinitely
    Evidence : design.md:40-43
    Happens  : cached menus have no expiry or refresh rule, so changed ingredients
               or allergen data may not reach parents
    Fix      : version menu data, set a bounded freshness window, and force refresh
               before ordering when the server version changes

R11 [Medium]  Growth plan does not address the database bottleneck
    Evidence : design.md:7, 13-16
    Happens  : adding an API server does not add database capacity; PostgreSQL remains
               on one machine and the busiest 30 minutes have no load estimate
    Fix      : measure peak order rate and query load, separate database hosting from
               the app, and load-test the expected term-start burst
```

## 4. KEEP

- PostgreSQL is a sensible fit for orders, payments, and stock that need transactional updates.
- Integer cents avoid floating-point money errors [design.md:53-55].
- HTTPS and provider-hosted card entry reduce exposure of payment card data [design.md:56-57].
- Adding API capacity can help once the database and shared state are handled appropriately.

## 5. FIX PLAN

1. **R1–R4: Correct order and payment integrity.** Derive prices on the server, enforce object-level authorization, verify signed payment events, and atomically reserve portions. Cost: changes to order and payment flows plus focused integration tests. Rollback: retain the old route behind a feature flag, but do not accept unverified payment callbacks.
2. **R5, R9: Make order side effects recoverable.** Persist order state first; dispatch email and printing through durable jobs with idempotency keys and bounded retries. Cost: job-state and retry handling. Rollback: pause job dispatch and replay pending work after repair.
3. **R6: Establish recovery before adding schools.** Copy encrypted backups to a separate failure domain, set recovery targets, and perform a restore drill. Cost: backup storage and scheduled recovery practice. Rollback: retain the current dump while validating the new backup path.
4. **R7–R8: Reduce staff and child-data exposure.** Create individual school-scoped accounts, remove request-body logging, and set log retention and access rules. Cost: account migration and operational changes. Rollback: keep a controlled break-glass account with a rotation procedure; do not restore body logging.
5. **R10–R11: Make term-start behavior measurable.** Add menu versioning and freshness rules; measure and load-test the morning burst, including database saturation and dependency delays. Cost: instrumentation and a representative test environment. Rollback: revert menu refresh behavior or app capacity changes independently.

## 6. VERIFY

- Confirm every order read and write checks the parent’s relationship to the child and school.
- Confirm callback signature verification, amount and currency matching, replay protection, and valid state transitions.
- Run simultaneous stock reservations and verify inventory never becomes negative.
- Simulate payment, email, and printer timeouts; confirm orders remain visible and side effects can be retried safely.
- Restore a backup onto a separate machine and measure achieved RPO and RTO.
- Confirm staff accounts are individual and school-scoped; verify logs contain no allergy notes or request bodies.
- Load-test the expected 07:30–08:00 burst for 5,000 children and identify the first saturated component.
