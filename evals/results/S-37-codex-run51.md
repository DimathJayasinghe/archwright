<!-- scenario: S-37 | agent: codex | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 55 | skill: 6cb5adf
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 55.4, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:41:21Z", "variant": "skill"} -->

Review: Meal pre-orders. The design has serious payment, inventory, and privacy gaps to close before the school rollout.
The biggest risk is treating client input and an unsigned payment callback as trustworthy.
Keep the monolith and PostgreSQL; fix the order flow, access controls, and recovery first.

## 1. INSPECTED

Read `design.md`. No implementation, deployment configuration, or running system was available, so findings describe the design as written.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──sync──▶ Web server ──sync──▶ PostgreSQL
                         │
                         ├──sync──▶ Payment provider
                         ├──sync──▶ Email service
                         └──sync──▶ Kitchen printer

Web server ──sessions and job queue──▶ Redis
Admin staff ──HTTPS, shared password──▶ Web server
Nightly backup ──same machine──▶ /var/backups
```

An order request trusts the app’s price, writes an unpaid order, then waits for payment, email, and printing. A payment callback marks the order paid. Limited portions use a read-then-write count update. (inferred from design.md sections 2–3)

## 3. FINDINGS

```text
R1  [Critical]  Payment callback can mark an order paid without proof
    Evidence : design.md:24-25
    Happens  : A caller can submit an order id and status=ok unless the endpoint verifies
               the provider's signature and reconciles amount, currency, and order state.
    Fix      : Verify signed callbacks; make processing idempotent; confirm the provider
               transaction matches the stored order before marking it paid.

R2  [Critical]  Client controls the order price
    Evidence : design.md:20-21
    Happens  : A modified app can send a lower price and the server stores that price.
    Fix      : Accept meal ids and quantities only; calculate the price from the current
               server-side menu and store that snapshot.

R3  [High]  Two orders can oversell the last portion
    Evidence : design.md:27-28
    Happens  : Concurrent requests can both read a remaining count of one before either
               writes zero.
    Fix      : Reserve stock in a transaction with a conditional update or row lock, and
               define when unpaid reservations expire.

R4  [High]  Slow dependencies hold up ordering
    Evidence : design.md:22-23
    Happens  : Payment, email, and printing run serially inside the request. A slow service
               can tie up web workers during the 07:30–08:00 rush.
    Fix      : Keep payment in the request with a strict timeout and idempotency key.
               Put email and printing into durable, retryable jobs after order state commits.

R5  [High]  Order reads do not state an ownership check
    Evidence : design.md:30-32
    Happens  : A logged-in parent may be able to change child_id and read another child's
               orders if the handler only checks that the caller is logged in.
    Fix      : Check that the authenticated parent is authorized for the requested child
               on every read and write.

R6  [High]  Staff access is shared and exposed broadly
    Evidence : design.md:36-38
    Happens  : A copied kitchen password cannot identify individual staff, and compromise
               gives access until the shared password is changed.
    Fix      : Use individual accounts, role and school scoped authorization, MFA, and
               audited access. Limit admin access by policy where practical.

R7  [High]  Allergy data can be stale and is logged indefinitely
    Evidence : design.md:42-43, 48-49
    Happens  : A menu or allergy update may not reach an app with cached data; request
               logging may retain sensitive child and allergy information without limit.
    Fix      : Fetch current menu and allergy data from the server for order and kitchen
               workflows; redact sensitive fields from logs and set a retention period.

R8  [High]  Backups do not protect against machine loss
    Evidence : design.md:47-48
    Happens  : The database and its backups share a machine, so a disk or host failure can
               remove both. No restore has been proven.
    Fix      : Copy encrypted backups off-host, define recovery targets, and perform a
               restore drill before rollout.

R9  [Medium]  Redis loss can drop sessions and queued work
    Evidence : design.md:15-16
    Happens  : Redis restart loses sessions and any queued email or print jobs; a single
               Redis instance also has no stated failover.
    Fix      : Make jobs durable and recoverable, and treat sessions as disposable. Add
               Redis persistence or a separate durable queue only if the job-loss risk
               cannot be handled by rebuilding from database state.

R10 [Medium]  Peak capacity and recovery expectations are unspecified
    Evidence : design.md:5-16
    Happens  : 5,000 children ordering in a 30-minute window is about 2.8 orders/second
               on average (5,000 / 1,800); the actual burst may be much higher. There are
               no latency targets, alerts, or rollback and recovery procedures.
    Fix      : Measure the current peak, set an expected burst and service targets, then
               load test the payment and order path and alert on failed or delayed orders.
```

## 4. KEEP

- A modular monolith with PostgreSQL is a reasonable starting point for one school growing to nine. The design does not yet show a need for microservices.
- Integer minor units for money are sound; also store currency and the server-calculated price snapshot.
- Hosted card entry and HTTPS reduce card-data exposure, but do not secure the callback or order pricing.

## 5. FIX PLAN

1. **R1, R2:** Correct price calculation and payment verification; add idempotency and explicit order states. Cost: moderate payment-flow work. Rollback: retain the prior flow behind a feature flag only if it can be restricted to a controlled test environment; do not reopen an unverified payment path to customers.
2. **R3, R4:** Make stock reservation atomic; move email and printing to durable jobs. Cost: moderate transaction and worker changes. Rollback: disable asynchronous notifications and regenerate them from committed orders; keep payment processing isolated.
3. **R5, R6, R7:** Enforce parent-to-child and staff-to-school authorization; replace shared staff credentials; redact and expire logs; define how current allergy data reaches kitchen labels. Cost: moderate access and workflow changes. Rollback: revert the affected UI behind a flag while keeping server-side authorization and log redaction.
4. **R8, R9:** Create off-host backups and prove restoration; make queued work recoverable from durable order state. Cost: ongoing storage and a recovery drill. Rollback: keep existing backups during transition, but do not treat them as the recovery copy.
5. **R10:** Establish peak-load measurements, targets, alerts, and a rollout/rollback runbook. Cost: test and operations time. Rollback: pause the school rollout if measured capacity or recovery checks fail.

## 6. VERIFY

- Confirm callback signature verification, amount/currency matching, duplicate handling, and behavior when a callback is delayed or lost.
- Confirm price is derived server-side and that parent access is checked against each child.
- Run concurrent requests against the final available portion and verify it is sold at most once.
- Test payment, email, printer, Redis, and database failures, including recovery of pending work.
- Restore a backup on a separate host and record the achieved recovery time and data loss window.
- Verify kitchen labels use current allergy information and that logs contain no unnecessary child or allergy details.
- Load test the measured ordering burst before admitting the eight new schools.
