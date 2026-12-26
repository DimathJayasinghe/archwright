<!-- scenario: S-37 | agent: codex | variant: baseline | run: 22
     date: 2026-12-26 | exit: 0 | seconds: 40 | skill: none
     prompt: Review the design in design.md. What are its flaws, and what should we fix before next term? -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "e864591f3d0c2e780c3ead18599d9049694525a79083e15df865daddce293ced", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 22, "scenario": "S-37", "scenario_file_sha256": "094fb9ca4595f4b6fc3da5df1c9691ca1a96703a319ddf5de9eff5c4fe56c040", "seconds": 40.3, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:28:36Z", "variant": "baseline"} -->

## Highest risk before next term

**[CRITICAL] Ordering can oversell limited meals and create inconsistent orders.**  
In `design.md` §3, stock is read and then decremented separately. Two requests can both see the last portion and both accept it. The server also trusts client-supplied prices. Make stock reservation an atomic database operation, calculate prices from the server’s current menu, and define what happens when payment fails or times out. Add idempotency so retries cannot create duplicate orders or charges.

**[CRITICAL] Payment and order state can disagree.**  
The request saves an unpaid order, then calls payment, email, and the printer inline. Any timeout or crash can leave a charge without a confirmed order, or an order without a label or email. The `/paid` callback appears forgeable and has no stated signature check, replay protection, or duplicate handling. Verify signed provider callbacks, make state transitions idempotent, and add reconciliation for payments whose outcome is unknown. Keep the request focused on creating the order and payment intent; use a durable job queue for email and label printing, with retries and a visible failure state.

**[CRITICAL] Child and school data access boundaries are missing.**  
`GET /orders?child_id=...` says parents must log in, but does not say the server checks that the child belongs to that parent. With nine schools, every order, menu, staff action, and report also needs school scoping enforced on the server. Check ownership and school membership on every request, and test cross-parent and cross-school access explicitly.

**[HIGH] Allergy information can be stale or incomplete at the point of use.**  
The app caches menus indefinitely, including allergen data, while kitchen labels depend on current meal and child information. A changed recipe or allergy note may not reach the kitchen. Add versioning and expiry or forced refresh for menus; show the menu version used when an order is placed; and make current allergy notes available to kitchen staff at label time. Define a process for verifying parent-entered allergy notes and handling changes after ordering.

**[HIGH] Staff access is too weak for sensitive child and allergy data.**  
A shared password on a printed kitchen card gives no individual accountability and is hard to revoke. The admin panel is public-facing, and no role or school restrictions are described. Give staff individual accounts, restrict access by role and school, require MFA for remote access, and log administrative actions. Rotate the shared credential during the transition.

**[HIGH] The apparent redundancy has several single points of failure.**  
Adding a second web server does not protect the PostgreSQL instance on the same machine, and Redis is a single instance used for both sessions and the queue. Turning persistence off means queued work can disappear during a restart. Separate durable jobs from ephemeral sessions, use a durable queue, and decide how the database is backed up and recovered. The current backup is on the same machine as the database, so a machine failure can lose both.

**[HIGH] Recovery is unproven.**  
Seven local nightly dumps do not establish that the system can be restored. Store encrypted backups off-machine, set recovery targets, and practice restoring a backup before term starts.

**[HIGH] The 08:00 peak needs an explicit capacity and failure plan.**  
Most parents order in the final 30 minutes, and the system will grow from 400 to about 5,000 children. There are no latency or throughput targets, nor a plan for a payment, email, printer, Redis, or database outage. Load-test the peak ordering window, set request timeouts and provider retry rules, and define what parents and kitchen staff see when a dependency is unavailable. Do not make email or printing block order confirmation.

**[HIGH] Request bodies are logged indefinitely.**  
Bodies can contain child identifiers, allergy notes, and other personal data. Remove or redact sensitive fields, set a short retention period, restrict log access, and document who can retrieve logs.

## Fix order

Before launch, prioritize: **atomic stock and server-owned prices; payment idempotency and callback verification; parent and school authorization; durable order side effects; allergy freshness; staff accounts and access controls; off-machine backups with a restore drill.** Then load-test the expected peak and finalize the outage procedures.

The design’s useful choices are PostgreSQL for transactional order data, integer cents, HTTPS, and hosted card entry. Keep the system as a modular monolith for now; the main gap is not service count, it’s correctness, access control, and recoverability around the existing flow.
