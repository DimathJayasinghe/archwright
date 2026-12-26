<!-- scenario: S-37 | agent: codex | variant: baseline | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 46 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 46.4, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:23:08Z", "variant": "baseline"} -->

The design has a sensible starting point: PostgreSQL fits orders and payments, prices use integer cents, traffic uses HTTPS, and the hosted card form keeps card numbers off your servers. The bigger risks are correctness and recovery, especially during the 07:30–08:00 rush.

## Fix before next term

1. **Make limited portions safe under concurrent orders — critical.**  
   The read-then-decrement in [design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:27) can let two requests claim the last portion. Reserve inventory with an atomic database update inside a transaction, and define what happens when payment fails or times out so reservations are released.

2. **Calculate prices on the server — critical.**  
   The app supplies prices and the server stores them ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:20)). A modified client could submit a lower price. Accept meal IDs and quantities; look up the current menu price server-side and record that price as the order snapshot.

3. **Secure the payment callback and make payment updates idempotent — critical.**  
   `/paid?order_id=...&status=ok` ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:24)) doesn’t describe provider signature verification, amount/currency checks, or duplicate and out-of-order events. Verify callbacks using the provider’s signed webhook mechanism, validate the expected amount, and make repeated events safe. Use explicit order/payment states, including failures and expiry.

4. **Move email and printing out of the order request — high.**  
   A slow or unavailable provider, email service, or printer can hold up the parent’s request or leave a partially processed order ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:22)). Commit the order and an outbound job together, return promptly, and process notifications and print jobs with retries and a visible failure path. Ensure retries cannot create duplicate charges or labels.

5. **Back up somewhere else and prove restoration — critical.**  
   A database dump on the same machine ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:47)) can disappear with the database. Store encrypted backups separately, set recovery-point and recovery-time targets, and test a restore before launch. Also clarify whether PostgreSQL remains on one machine after the second web server is added: that would still be a major availability bottleneck.

6. **Replace shared admin credentials and restrict access — high.**  
   A shared password printed in the kitchen and an admin panel reachable from anywhere ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:36)) offer no individual accountability and make access hard to revoke. Give staff individual accounts, school-scoped permissions, MFA, and audit records; limit access where practical.

## Also fix or explicitly decide

- **Check authorization on every child’s orders.** Requiring login alone does not prove that a parent may read the supplied `child_id` ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:32)). Derive or verify the parent-child relationship on the server.
- **Stop logging raw request bodies indefinitely.** Logs may contain child details, allergy notes, or other sensitive data ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:48)). Redact sensitive fields, restrict access, and set a retention period.
- **Set a freshness policy for menus and allergens.** “Until reinstall” can leave parents and kitchen staff with stale information ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:42)). Add versioning and expiry or push invalidation, and make the kitchen’s current order/label view use authoritative data.
- **Treat allergy notes as safety-critical data.** Define who can update them, how changes reach kitchen staff, and how staff confirm they are using current notes. Parent-entered notes should not silently replace the school’s operational allergy process.
- **Clarify Redis failure behavior.** With persistence off, a restart can lose sessions and queued jobs ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:15)). Decide which data can safely be lost; use a durable job queue or ensure jobs can be rebuilt from database state.
- **Measure the peak, not just total enrollment.** Five thousand children is not the same as five thousand simultaneous orders, but the concentrated 30-minute window is the key capacity scenario ([design.md](/tmp/archwright-eval-S-37-akogd2rf/design.md:9)). Load-test that window and set latency and failure targets before choosing infrastructure.

**Top priorities:** atomic inventory reservation; server-side pricing plus verified, idempotent payment handling; and off-machine backups with a successful restore drill. Those address the clearest paths to overselling, incorrect charges, and unrecoverable data loss.
