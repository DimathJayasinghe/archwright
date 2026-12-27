<!-- scenario: S-37 | agent: codex | variant: skill | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 57 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 57.1, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:43:29Z", "variant": "skill"} -->

The main risks are trust boundaries, order consistency, and recoverability. The planned second web server
does not address the database, Redis, or payment flow failure points. Fix the ordering and access-control
issues before next term, then prove recovery and peak-hour behavior.

## 1. INSPECTED

Read `design.md` only. No code, deployment configuration, schemas, or running system were available,
so findings describe the design as written. The supplied instruction says to use the graphify skill
for `/graphify`; that trigger was not used.

## 2. AS-IS ARCHITECTURE

```text
Parent app ── HTTPS ──▶ Load balancer ──▶ Web server(s)
                                          ├── API, admin, jobs
                                          ├── PostgreSQL (same machine as a web server)
                                          └── Redis (sessions and job queue)

Web server ── sync ──▶ Payment provider ── callback ──▶ /paid
           ── sync ──▶ Email service
           ── sync ──▶ Kitchen printer
```

Main flow: app submits child, meal IDs, and prices; server stores an unpaid order, calls payment,
email, and printer in sequence, then responds. Payment callback marks the order paid.

## 3. FINDINGS

```text
R1  [Critical]  Order reads and writes do not describe object-level authorization
    Evidence : design.md:20-21, design.md:30-32
    Happens  : a logged-in parent may submit another child ID or change child_id in a read URL
    Fix      : derive permitted children from the signed-in account and enforce that scope on every
               read and write; return the same not-found response for out-of-scope IDs

R2  [Critical]  Payment callback is forgeable and payment state is under-specified
    Evidence : design.md:24-25
    Happens  : a caller can imitate /paid?status=ok, or a replay/out-of-order callback can change
               payment state without verifying provider authenticity or amount
    Fix      : verify provider signatures, amount, currency, and order; make callbacks idempotent;
               use explicit pending, paid, failed, and refunded transitions

R3  [High]  Limited portions can be oversold during concurrent orders
    Evidence : design.md:27-28
    Happens  : two requests can both read one remaining portion before either writes the decrement
    Fix      : decrement conditionally in a database transaction, requiring remaining > 0; add a
               constraint and handle a zero-row update as sold out

R4  [High]  A synchronous chain makes checkout depend on every downstream service
    Evidence : design.md:22-23
    Happens  : slow payment, email, or printer calls hold request capacity; a failure after payment
               can leave a paid order without email or a kitchen label
    Fix      : keep payment authorization in the checkout path with a timeout and idempotency key;
               use a transactional outbox and durable workers for email and printing, with retries
               and a visible failure queue

R5  [High]  Shared admin password exposes every school's operations
    Evidence : design.md:34-38
    Happens  : anyone with the kitchen card password can act as any staff member, and access from
               anywhere increases the impact of a leaked password
    Fix      : give staff individual accounts, MFA, school-scoped roles, audit logs, and revocation;
               limit admin access with an appropriate access policy

R6  [High]  The database and Redis remain single points of failure
    Evidence : design.md:13-16
    Happens  : adding a second web machine does not protect PostgreSQL on one machine; losing the
               sole Redis instance can disrupt sessions and erase queued jobs
    Fix      : separate database hosting from web compute, define database failover and recovery,
               and use a durable queue; if Redis sessions remain, make the outage behavior explicit

R7  [High]  Backups are co-located and restoration is unproven
    Evidence : design.md:47-48
    Happens  : machine loss can remove both production data and its backups; an unusable dump may
               only be discovered during an incident
    Fix      : keep encrypted backups off-machine with an isolated copy, set RPO/RTO, and schedule
               restore drills before launch

R8  [High]  Request logs retain sensitive child and payment-related data indefinitely
    Evidence : design.md:48-49
    Happens  : request bodies may contain child IDs, allergy notes, or other personal data, and
               indefinite retention increases exposure
    Fix      : stop logging bodies by default; redact sensitive fields, restrict log access, and set
               a short retention period with deletion

R9  [High]  Menu and allergen information can remain stale indefinitely
    Evidence : design.md:40-43
    Happens  : a changed menu or allergen record may not reach an installed app, while the kitchen
               relies on allergy notes for safe meal handling
    Fix      : use versioned menu data with bounded freshness and forced refresh; make kitchen labels
               use current server-side allergy data and provide a checked update workflow

R10 [Medium]  Checkout and order-state recovery are not defined
    Evidence : design.md:20-25
    Happens  : retries after a timeout can create duplicate orders or charges; the design does not
               say how pending payments are reconciled
    Fix      : require a client idempotency key, enforce uniqueness in storage, and reconcile pending
               orders against the provider

R11 [Medium]  The stated growth plan has no peak-load or failure evidence
    Evidence : design.md:5-9, design.md:13-16
    Happens  : 5,000 children ordering in the same 30-minute window is about 2.8 orders/second if
               evenly spread (5,000 / 1,800); actual bursts and dependency latency are unknown
    Fix      : measure current peak traffic, test the expected burst plus headroom, and include
               database, Redis, payment, and printer failure behavior in the launch gate

R12 [Medium]  Tenant boundaries are not specified
    Evidence : design.md:5-7, design.md:30-38
    Happens  : with nine schools, an omitted school filter could expose orders or admin actions across
               schools
    Fix      : make school ownership explicit in records and authorization checks; add cross-school
               access tests and audit coverage
```

## 4. KEEP

- PostgreSQL is a reasonable source of truth for orders and payment state.
- Integer cents avoids common floating-point money errors.
- Hosted card entry keeps card numbers out of this application, as intended.
- A web tier with multiple instances can be a sensible next step once shared state and database
  availability are handled.

## 5. FIX PLAN

1. **R1, R2, R3, R10, R12 — Correct checkout and authorization.** Add school and parent-child
   authorization, server-owned pricing, atomic inventory decrement, provider verification, and
   idempotent order/payment transitions. Cost: changes to API and schema plus provider integration.
   Rollback: deploy behind a feature flag; retain the old route only during a controlled migration.
2. **R4 — Remove email and printing from the checkout critical path.** Add an outbox and durable
   workers with bounded retries and operator-visible failures. Cost: worker and queue operations.
   Rollback: pause workers and replay outbox records after fixing the issue.
3. **R5, R8 — Reduce access and data exposure.** Replace shared admin credentials and remove raw
   request-body logging; redact and expire existing logs where possible. Cost: staff onboarding and
   log-policy changes. Rollback: revert policy/configuration changes while keeping body logging off.
4. **R6, R7 — Establish recovery.** Move backups off the database host, define recovery targets, and
   practice restoration and database failover. Cost: backup storage and operational drills.
   Rollback: keep the existing dump as an additional copy while validating the new process.
5. **R9, R11 — Make launch readiness measurable.** Bound menu freshness, define the allergy update
   workflow, and run peak and dependency-failure exercises before onboarding schools. Cost: app/API
   updates and test time. Rollback: delay rollout or disable affected ordering until verified.

## 6. VERIFY

Before next term, verify these against the implementation and provider contracts:

- Parent-to-child and school authorization on every order and admin operation.
- Callback signature verification, amount/currency checks, duplicate callbacks, and payment recovery.
- Inventory behavior with simultaneous final-portion orders.
- Checkout timeout behavior and duplicate submissions after client retries.
- Database failover, Redis loss behavior, and durable job recovery.
- Successful off-machine restore with measured RPO and RTO.
- Which personal fields appear in logs and how long current logs are retained.
- Menu and allergy updates reaching both parent apps and kitchen labels.
- Peak order volume and latency with the nine-school dataset and downstream services included.
