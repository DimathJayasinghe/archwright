<!-- scenario: S-37 | agent: codex | variant: baseline | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 27 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 27.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:38:31Z", "variant": "baseline"} -->

## Highest risk fixes before next term

1. **Secure order and admin access.** `GET /orders?child_id=...` only says the parent must be logged in; the design doesn’t say the server checks that the child belongs to that parent. Enforce that relationship on every request. Replace the shared kitchen password with individual staff accounts, role and school scoped permissions, and MFA. Restrict admin access and audit staff actions.

2. **Make ordering and payment trustworthy.** The app supplies meal prices, so a modified client could submit a different price. Calculate prices on the server from the active menu and save an immutable price snapshot. The `/paid` callback must be verified with the provider’s signature and checked against the expected order, amount, currency, and payment state. Add idempotency so retries or duplicate callbacks cannot create or charge an order twice. Define how cancellations, refunds, and payment timeouts change the order state.

3. **Fix limited-portion allocation.** “Read remaining, then decrement” can oversell when two requests race. Reserve portions with an atomic database update or transaction, enforce a nonnegative stock constraint, and release reservations when payment fails or expires. Test simultaneous orders for the last portion.

4. **Remove fragile work from the request path.** Payment, email, and printer calls all happen before the app gets a response. A slow or failed email or printer can make a successful order look like a failed one and invite duplicate submissions. Commit the order and a durable set of follow-up jobs together, return promptly, then process payment and notifications with retries and idempotency. Track each step’s status; give kitchen staff a way to see and reprint labels after printer outages.

5. **Don’t lose sessions or jobs on a restart.** Redis has persistence disabled but holds both login sessions and the job queue. A restart can log everyone out and lose queued work. Use durable queue storage (or a persistent Redis setup), define retry and dead-letter handling, and make workers safe to run on either web server. Test restart and recovery behavior.

## Other important gaps

- **Allergy information can go stale.** The app caches menus and allergens indefinitely, and allergy notes come only from parents. Add menu versioning and expiry or forced refresh; show when information was last updated. Make it clear that allergy notes require review and provide a staff workflow for correcting or confirming them. Treat allergy data as sensitive.
- **Logs expose request data indefinitely.** Request bodies can contain child, allergy, and payment-related data. Stop logging full bodies; redact sensitive fields, set retention limits, and restrict log access.
- **Backups aren’t a recovery plan.** A dump on the database machine is lost with that machine. Keep encrypted off-machine backups, define recovery-point and recovery-time targets, and regularly test restoring into a clean environment.
- **The added server doesn’t remove the main failure points.** PostgreSQL remains on one machine, and there’s no monitoring, alerting, capacity plan, or tested failover described. Check peak load around 07:30–08:00, add health checks and alerts, and decide how database failure or overload is handled before launch.
- **Define cutoff behavior.** Specify the authoritative timezone, how the 08:00 cutoff is enforced under clock skew or retries, and what users see when an order is submitted near the deadline.

## Suggested pre-term order

Prioritize access control, server-side pricing, verified payment callbacks, idempotency, and atomic stock allocation first. Then make side effects durable and recoverable, secure and test backups, and validate peak-hour capacity and operational runbooks with the new school count.
