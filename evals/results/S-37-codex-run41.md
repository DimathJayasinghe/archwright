<!-- scenario: S-37 | agent: codex | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 60 | skill: 011ba06
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 60.1, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:34:11Z", "variant": "skill"} -->

**Review** — The design has several launch blockers before nine schools join. The biggest are order/payment correctness, staff and child data access, and recovery from a machine or Redis failure. The document gives no measured 07:30–08:00 traffic profile, so capacity still needs a load test.

## 1. INSPECTED

Read `design.md` only. No implementation, deployment configuration, database schema, or running system was available to inspect, so findings describe the design as written.

## 2. AS-IS ARCHITECTURE

```text
Parent app ──sync──▶ Load balancer ──▶ Web/API instances ──▶ PostgreSQL
                            │              │                    (same machine
                            │              ├──sync──▶ Payment   as one server)
                            │              ├──sync──▶ Email
                            │              └──sync──▶ Kitchen printer
                            │
                            └──────────────▶ Redis
                                            sessions + job queue
                                            persistence off

Staff ──HTTPS──▶ Public admin panel
Nightly backup ──local file──▶ /var/backups on the same machine
```

Order creation trusts client-supplied prices, then waits for payment, email, and printing in sequence. A payment callback later changes the order to paid. Limited portions are decremented after a read. Evidence: `design.md:20-28`.

## 3. FINDINGS

**R1 — [Critical] Order prices and child ownership are not enforced server-side**  
Evidence: `design.md:20-21, 30-32`  
Happens: A client can submit a different price, and the orders endpoint accepts a child ID without describing an ownership check.  
Fix: Calculate prices from the server’s current menu and authorize every child lookup against the signed-in parent and school.

**R2 — [Critical] Payment callback can mark orders paid without described verification**  
Evidence: `design.md:24-25`  
Happens: The callback uses query parameters and does not mention signature validation, amount/currency matching, replay protection, or idempotency. A forged or repeated callback could corrupt payment state.  
Fix: Verify the provider’s signed webhook, match order/amount/currency, and make processing idempotent. Keep payment state transitions explicit.

**R3 — [High] Inventory updates can oversell under concurrency**  
Evidence: `design.md:27-28`  
Happens: Two requests can both read a portion count above zero before either writes the decrement.  
Fix: Reserve portions with a conditional atomic update or row lock in a transaction; reject when no portion remains. Define how failed or abandoned payments release reservations.

**R4 — [High] External calls in the order request make ordering fragile**  
Evidence: `design.md:21-25`  
Happens: Payment, email, or printer delays can stall requests. A timeout after payment but before the response can lead to duplicate orders or charges on retry. Email or print failure can leave a paid order without the corresponding notification or label.  
Fix: Add an idempotency key for order submission. Commit the order and an outbox record together; process email and printing asynchronously with bounded retries and deduplication. Define payment failure and refund/compensation behavior.

**R5 — [High] Staff access and school isolation are under-specified**  
Evidence: `design.md:32, 34-38`  
Happens: A shared password printed in the kitchen is hard to revoke or audit. Public reachability plus no stated MFA, per-user accounts, or role checks risks unauthorized access. The design also does not say how requests are restricted to a staff member’s school.  
Fix: Use individual staff accounts, MFA, least-privilege roles, and server-side school scoping on every admin and order query.

**R6 — [High] Allergy data can be stale or exposed**  
Evidence: `design.md:5-7, 42-43, 48-49`  
Happens: Menu/allergen data can remain cached indefinitely, so parents may order against outdated safety information. Allergy notes are sensitive child data, yet request bodies are logged indefinitely.  
Fix: Give menu/allergen data a short, explicit freshness policy and a way to invalidate it. Redact request bodies, restrict access to allergy notes, define retention, and verify encryption at rest.

**R7 — [High] The apparent redundancy leaves critical single points of failure**  
Evidence: `design.md:13-16`  
Happens: The second web server does not protect PostgreSQL if it remains on one machine. Redis has one instance and no persistence, so a failure can lose sessions and queued work.  
Fix: Move PostgreSQL off the web host and set an explicit availability target. Make jobs recoverable from durable database/outbox state; treat Redis as a rebuildable cache or add suitable durability. Exercise failover before term.

**R8 — [High] Backups do not provide reliable recovery**  
Evidence: `design.md:47-48`  
Happens: A disk or host failure can destroy both the database and its local backup. A nightly dump can lose up to a day of orders, and no restore has been tested.  
Fix: Store encrypted backups in a separate failure domain, define RPO/RTO, and complete a restore drill before launch.

**R9 — [Medium] Capacity is not demonstrated for the concentrated ordering window**  
Evidence: `design.md:6-9, 13-16`  
Happens: 5,000 children over 30 minutes would average about 2.8 orders/second if everyone ordered once and traffic were uniform (`5,000 / 1,800`). The design says most orders arrive in that window, but provides no peak shape or measurements; the sequential dependency chain can dominate even at modest volume.  
Fix: Measure expected concurrent orders and dependency latency, then load-test the full path at a stated peak with headroom. Verify database connection limits across both web instances.

## 4. KEEP

- PostgreSQL is a reasonable source of truth for orders and payment state at this scale; keep it unless measurements show it cannot meet the target.
- Integer cents avoids common floating-point money errors.
- Hosted card entry reduces card-data exposure, provided the server still validates payment callbacks and stores only necessary provider references.
- A small application architecture is appropriate; the design does not need a microservices split to address these issues.

## 5. FIX PLAN

1. **R1, R2, R3:** Fix price calculation, ownership checks, webhook verification, idempotency, and atomic inventory reservation. Cost: changes to order/payment logic and schema. Rollback: feature-flag the new ordering path while retaining the old path only if the unsafe behaviors are disabled.
2. **R4:** Add a transactional outbox and durable, idempotent email/print workers. Cost: worker lifecycle and operational monitoring. Rollback: pause consumers and replay from the outbox; do not revert to untracked side effects.
3. **R5, R6:** Replace shared staff credentials, enforce school-scoped authorization, redact logs, and define allergy/menu freshness and retention. Cost: account rollout and client cache changes. Rollback: keep both login paths briefly only if the shared credential is restricted and time-boxed.
4. **R7, R8:** Separate database failure from app-host failure, establish durable job recovery, move backups off-host, and run a restore/failover drill. Cost: infrastructure and operational work. Rollback: restore the previous topology only with a verified backup and documented accepted downtime.
5. **R9:** Load-test the ordering window and set latency/error targets with alerts. Cost: test environment and monitoring. Rollback: limit rollout to a pilot school if the measured target is missed.

## 6. VERIFY

Before term, verify against the implementation and deployment:

- Parent-to-child and staff-to-school authorization on every read and write.
- Webhook signature, amount/currency matching, replay handling, and duplicate order/payment behavior.
- Inventory behavior with simultaneous orders and payment failures.
- Queue recovery after Redis, worker, and host restarts; no lost or duplicate labels/emails.
- Backup isolation, restore time, and recovered data loss against the chosen RPO/RTO.
- Menu/allergen update propagation, allergy-note access, log redaction, and retention.
- Peak load test results for the actual ordering window, including payment/email/printer slowness.
