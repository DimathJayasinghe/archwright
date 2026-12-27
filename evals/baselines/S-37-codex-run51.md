<!-- scenario: S-37 | agent: codex | variant: baseline | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 25 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 25.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:37:44Z", "variant": "baseline"} -->

The design has a few **release blockers** before nine schools join. The riskiest are unreliable order/payment handling during the 07:30–08:00 rush, weak admin access, and allergy data that can go stale.

## Fix before next term

1. **Make ordering safe under concurrency and retries.**  
   The stock check and decrement can race, so two orders may take the last portion. Make the decrement atomic in PostgreSQL and reject the order if no portion remains. Add an idempotency key so app retries cannot create duplicate orders or charges. Validate meal IDs and calculate prices on the server; never trust prices sent by the app.

2. **Move payment, email, and printing out of the request path.**  
   A slow or unavailable provider, email service, or printer can make the order request fail or hang after some side effects have already happened. Save the order and durable work record transactionally, then process each side effect asynchronously with retries and clear status. Redis with persistence disabled is not a reliable sole job queue; use a durable queue or PostgreSQL-backed outbox. Define how staff can identify and resolve orders whose payment or printing status is uncertain.

3. **Verify payments securely.**  
   `/paid?order_id=...&status=ok` is not enough to establish that money was collected. Verify signed provider webhooks, check the provider’s payment ID, amount, currency, and order association, and make webhook handling idempotent. Reconcile local payment state with the provider.

4. **Protect staff and parent data.**  
   Replace the shared printed admin password with individual staff accounts, MFA, role-based access, and school-level authorization. A parent-supplied `child_id` must be checked against that parent’s permissions on every request; being logged in alone is insufficient. Add rate limits and audit logs for sensitive admin actions.

5. **Treat allergy information as safety-critical and private.**  
   Parent-entered notes may be incomplete or wrong. Give staff a clear, current source of allergy information and a process to verify changes; don’t present notes as medically validated. Avoid putting unnecessary allergy details on broadly visible labels, and restrict access and retention. App-cached menus and allergens need expiry/versioning and a way to invalidate or refresh them when information changes.

6. **Replace the backup and incident plan.**  
   A backup on the database machine does not protect against machine loss, and no restore test means recovery is unproven. Store encrypted backups separately, define recovery point and recovery time targets, and rehearse restores before launch. Add monitoring and alerting for order/payment/queue failures, printer outages, and database capacity; “a school phones us” is not an operational plan.

## Validate for the new scale

The busiest 30 minutes matter more than the total of 5,000 children. Load-test the full flow at and above expected peak traffic, including retries and provider latency. Two web servers also require shared session storage that survives Redis restarts, health checks, safe database connection limits, and a deployment/rollback plan. The single PostgreSQL instance remains a failure point; decide whether its outage risk is acceptable and document the recovery path.

## Other decisions to clarify

- Define order states and transitions, including cancellation, refunds, partial failures, and changes after the 08:00 cutoff.
- Set log retention and redact request bodies; indefinite raw-body logging is a privacy and security risk.
- Add database constraints and an audit trail for prices, menu versions, stock changes, and payment events.
- Document ownership, support hours, and escalation steps for schools.

I’d treat secure payment verification, atomic stock handling, idempotency, staff access controls, allergy freshness, and tested off-machine backups as the minimum launch gate.
