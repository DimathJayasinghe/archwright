<!-- scenario: S-37 | agent: codex | variant: baseline | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 24 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 24.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:39:02Z", "variant": "baseline"} -->

## Highest risk flaws

- **Order prices are controlled by the app.** A modified client can submit a lower price. The server should look up the current menu and price, validate the child’s school and eligibility, and calculate the total itself.
- **Limited portions can oversell.** Reading a count and then decrementing it is not atomic; concurrent orders can both claim the last portion. Reserve inventory with a database transaction and an atomic conditional update, with a clear policy for what happens when payment fails.
- **The payment flow can leave orders inconsistent.** Provider calls, email, and printer output all happen inline, so a timeout or retry can create duplicate orders, charges, emails, or labels. Use an idempotent order/payment flow, verify signed provider webhooks, and process notifications and printing asynchronously from a durable queue. Make webhook handling safe to retry and reconcile payment status with the provider.
- **The design exposes children’s sensitive data.** `GET /orders?child_id=...` must verify that the logged-in parent is authorized for that child; knowing an ID must not grant access. Allergy notes and order data need strict access controls and an audit trail.
- **The admin login is inadequate.** A shared password printed in the kitchen cannot identify staff, is easy to copy, and cannot be revoked per person. Give each staff member an account, require MFA, scope access by school and role, and log administrative actions.
- **Backups may not be recoverable.** A database dump on the same machine is lost with that machine, and no restore has been tested. Keep encrypted backups off-machine, monitor backup success, and rehearse restores with a defined recovery-time and recovery-point target.
- **Logs retain request bodies indefinitely.** Those bodies may contain children’s details, allergy information, or credentials. Stop logging raw bodies, redact sensitive fields, restrict log access, and set a retention period.

## Other fixes before next term

- **Make menus and allergen data refreshable.** An app cache that lasts until reinstall can show stale meals or allergy details. Add versioned menu updates and a way to invalidate or expire cached data. Treat allergy notes as safety-critical: validate and display them clearly, control who can edit them, and confirm kitchen labels show current notes.
- **Plan for the morning traffic spike.** Two web servers help only if jobs and sessions work across both. Redis persistence is off even though it holds sessions and the job queue, so a restart can log everyone out and lose queued work. Use a durable queue (or a database-backed outbox feeding one), define session recovery behavior, and load-test the 07:30–08:00 peak. Set capacity and alerting targets.
- **Avoid a single database machine as the next bottleneck and failure point.** Put PostgreSQL on managed or separately backed-up storage, monitor connection and disk pressure, and document failover. A second stateless web server does not make the database highly available.
- **Replace “a school phones us” with operational signals.** Add health checks, error and queue alerts, payment reconciliation, and a support/runbook path for schools and parents.
- **Review school and parent boundaries across all endpoints.** Enforce school-scoped authorization for menus, orders, staff actions, and reports; don’t rely on IDs or UI filtering.

Before launch, test the cases most likely to fail during the morning rush: simultaneous last-portion orders, payment timeouts and duplicate webhooks, server/Redis restarts, printer outages, unauthorized cross-school access, and restoring a backup.
