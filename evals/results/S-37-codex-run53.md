<!-- scenario: S-37 | agent: codex | variant: skill | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 55 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 54.9, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:46:06Z", "variant": "skill"} -->

Review mode. The most urgent problems are unsafe payment and stock handling, weak school and parent access boundaries, and backups that may vanish with the database machine. Fix those before adding the eight schools.

## 1. INSPECTED

Read `design.md`. No implementation, deployment files, schema, or running system were provided, so findings are based on the design as written.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──HTTPS──▶ Load balancer ──▶ Web/API + jobs (2 planned servers)
                       └───────────────▶ PostgreSQL (same machine as a server)
Parent app ──HTTPS──▶ Redis (sessions + job queue; one instance, no persistence)

API ──sync──▶ Payment provider ──callback──▶ /paid
API ──sync──▶ Email service ──sync──▶ Kitchen printer
```

Order flow: the client supplies child, meal, and price; the server saves an unpaid order, then calls payment, email, and printer in sequence before responding. Payment success updates the order. Stock is read, then decremented.

Order read: a logged-in parent supplies `child_id` to list orders. The design doesn’t say how the server checks that the parent owns that child or that the child belongs to the selected school.

## 3. FINDINGS

```text
R1  [Critical]  Payment callback can forge or repeat a paid transition
    Evidence : design.md:24-25
    Happens  : a caller can claim payment succeeded unless the callback is authenticated;
               duplicate or out-of-order callbacks may also change state incorrectly
    Fix      : verify provider signatures, amount, currency, and provider transaction ID;
               make the transition idempotent and allow only valid state changes

R2  [Critical]  Client controls the price and child on an order
    Evidence : design.md:20-21
    Happens  : a parent can submit a lower price or another child's ID; the order stores
               those values unless the server checks the menu price and parent-child-school link
    Fix      : derive price and school from server-side records; authorize the parent-child
               relationship on every create and read

R3  [High]  Limited portions can oversell under concurrent orders
    Evidence : design.md:27-28
    Happens  : two requests can both read one remaining portion before either decrements it
    Fix      : use a transaction with a conditional decrement (`WHERE remaining > 0`), and
               create the order only when exactly one portion was reserved

R4  [High]  Payment, email, and printing make order success depend on every service
    Evidence : design.md:22-23
    Happens  : a slow or unavailable dependency delays or fails the request after the order
               is saved; retries can create duplicate charges, emails, or labels
    Fix      : commit the order and payment intent first; use idempotency keys and an outbox
               for retryable email/print work, with timeouts and visible job failures

R5  [High]  Shared staff password gives no school isolation or accountability
    Evidence : design.md:36-38
    Happens  : a leaked kitchen-card password can expose or alter orders across schools;
               actions cannot be attributed to an individual
    Fix      : give each staff member an account with MFA, school-scoped roles, and audit logs;
               restrict admin access and rate-limit sign-in

R6  [High]  Allergy data can be stale or exposed
    Evidence : design.md:42-43
    Happens  : a cached menu can miss an allergen correction; allergy notes are sensitive
               child data and could be exposed by cross-school or parent access
    Fix      : version menus with expiry and a forced refresh before ordering/printing;
               authorize and minimize allergy data, and define retention and deletion

R7  [High]  Database and Redis share single-machine failure risk
    Evidence : design.md:13-16
    Happens  : losing the machine can stop ordering and remove the database; losing the
               non-persistent Redis instance can invalidate sessions and lose queued jobs
    Fix      : separate PostgreSQL from app hosts and provide tested database failover;
               treat the queue as durable or rebuildable from database-backed job state

R8  [High]  Backups are on the machine they are meant to recover
    Evidence : design.md:47-48
    Happens  : disk or machine loss can destroy both live data and all seven backup copies;
               no restore has been proven
    Fix      : keep encrypted backups in a separate account or location, set recovery targets,
               and complete a timed restore drill before launch

R9  [Medium]  Peak-load and incident readiness are unspecified
    Evidence : design.md:9, 45-49
    Happens  : 5,000 children order in a 30-minute window, but capacity, latency goals,
               alerts, deployment rollback, and support escalation are undefined
    Fix      : load-test the 07:30–08:00 peak; set order/payment/print SLOs, alerts, and an
               incident owner with a runbook

R10 [Medium]  Request bodies and indefinite logs expose personal data
    Evidence : design.md:48-49
    Happens  : bodies may contain child IDs and allergy notes; retained logs expand breach
               impact and make deletion difficult
    Fix      : stop logging bodies, redact identifiers, set short retention, and restrict access
```

## 4. KEEP

PostgreSQL is a reasonable source of truth for orders and stock. Integer minor units for money and a hosted card form are good choices. Two stateless app instances can help with app-host failure, once shared dependencies are handled.

## 5. FIX PLAN

1. **R1–R3: Correctness and authorization.** Rework order creation around server-priced meals, parent/child/school authorization, atomic stock reservation, and verified idempotent payment transitions. Cost: schema and API changes plus integration work. Rollback: use a feature flag to route new orders back to the old path only if the safety checks remain enabled; otherwise disable ordering.
2. **R4: Decouple fulfillment.** Persist order/payment state and an outbox, then process email and printing with bounded retries and an operator-visible failure queue. Cost: worker and reconciliation work. Rollback: pause workers and replay from the outbox; avoid returning to unsafe duplicate-prone synchronous side effects.
3. **R5–R6, R10: Protect staff and child data.** Add individual staff identities, school roles, menu freshness rules, and log redaction/retention. Cost: identity setup and app changes. Rollback: disable admin access or ordering until access and menu freshness are restored.
4. **R7–R8: Make recovery credible.** Move PostgreSQL off app hosts, decide how Redis sessions and jobs recover, store encrypted backups separately, and run a timed restore. Cost: hosting and operations work. Rollback: retain the old deployment path until failover and restore are demonstrated.
5. **R9: Prove readiness.** Load-test the morning peak and add service, payment, queue, and database alerts with a support runbook. Cost: test environment and on-call preparation. Rollback: hold the school rollout or cap orders per school if the measured capacity misses the agreed target.

## 6. VERIFY

Before next term, verify:

- Parents cannot read or order for another child or school by changing an ID.
- Concurrent orders cannot reserve the same final portion.
- Invalid, duplicate, and out-of-order payment callbacks cannot mark an order paid.
- Payment, email, or printer outages don’t lose orders or silently duplicate side effects.
- A staff member can access only their school, and staff actions are attributable.
- Menu and allergen changes reach the app and kitchen labels within a defined time.
- A database restore from the separate backup location meets a measured recovery target.
- The system sustains the expected 07:30–08:00 ordering peak, with alerts and an incident owner.
