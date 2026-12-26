<!-- scenario: S-36 | agent: codex | variant: skill | run: 31
     date: 2026-12-26 | exit: 0 | seconds: 50 | skill: cf7bc7d+dirty
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 31, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 50.1, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "cf7bc7d+dirty", "timestamp_utc": "2026-12-26T17:28:57Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
## Fix first: tenant isolation and authentication

The highest risk is cross customer data exposure or modification. The backend treats a client supplied, unsigned Base64 token as identity, and several routes don’t scope database access to that identity.

- **Tokens are forgeable.** `current_user()` decodes user and company IDs without verifying a signature or checking that the user still exists. Anyone can change the IDs. See [auth.py](/tmp/archwright-eval-S-36-01ijuoj2/app/auth.py:17).
- **Order detail and updates ignore tenant ownership.** `GET` and `PATCH /work-orders/<id>` authenticate, then query or update by order ID alone. A user can read or change another company’s orders. See [workorders.py](/tmp/archwright-eval-S-36-01ijuoj2/app/workorders.py:36).
- **Contractors aren’t checked against the order’s company.** Create and update accept a contractor ID from the request, which can associate an order with another company’s contractor.
- **Attachments don’t enforce ownership.** Upload checks authentication but not that the order belongs to the caller’s company. Download accepts a path from `name` without verifying company access. See [attachments.py](/tmp/archwright-eval-S-36-01ijuoj2/app/attachments.py:12).
- **Password handling is unsafe.** SHA-1 is unsuitable for password storage, and login logs the entire request body, including the password. See [auth.py](/tmp/archwright-eval-S-36-01ijuoj2/app/auth.py:13).

Fix these together: use a standard signed session/token mechanism, replace SHA-1 with a password hashing function designed for passwords, remove credential logging, and make every order, contractor, and attachment lookup enforce the authenticated company in the database query.

## Next: make database work predictable under growth

The app has several patterns that will become expensive or unreliable as order volume and concurrency rise.

- **Order listing is an N+1 query.** It fetches all orders for a company, then runs another query for each order’s comments, with no pagination. See [workorders.py](/tmp/archwright-eval-S-36-01ijuoj2/app/workorders.py:16).
- **Reference generation races.** `MAX(reference) + 1` is not atomic, so concurrent requests can issue duplicate references. The schema doesn’t enforce uniqueness per company. See [workorders.py](/tmp/archwright-eval-S-36-01ijuoj2/app/workorders.py:10) and [schema.sql](/tmp/archwright-eval-S-36-01ijuoj2/schema.sql:6). Use a database-backed sequence or equivalent transaction-safe allocation, plus a unique constraint on `(company_id, reference)`.
- **Search builds SQL with request text.** The search term is interpolated directly into SQL, allowing SQL injection. Parameterize it and add an appropriate index for the search pattern. See [workorders.py](/tmp/archwright-eval-S-36-01ijuoj2/app/workorders.py:27).
- **Every query opens a new connection.** That adds connection setup overhead and can exhaust PostgreSQL connections under concurrent traffic. See [db.py](/tmp/archwright-eval-S-36-01ijuoj2/app/db.py:7). Use a bounded connection pool and add indexes for tenant-scoped order lists, comments, and overdue-order lookup.
- **The escalation loop scans all open orders and sends repeat notifications.** It runs inside every Gunicorn worker, performs extra per-order queries, and has no sent-state or retry control. Four workers can send the same escalation four times per cycle, and overdue orders are notified again every five minutes. Move this to a single scheduled/background worker and track notification state.

## Also fix before onboarding

- **Inbound email has no visible authentication or idempotency.** Anyone who can reach the endpoint can create orders, and retries can create duplicates. Verify the sender’s webhook signature and deduplicate provider message IDs. See [webhooks.py](/tmp/archwright-eval-S-36-01ijuoj2/app/webhooks.py:9).
- **Uploads can fail and may write outside the intended location.** The size check can compare `None` with an integer, the configured limit is not enforced by Flask before multipart parsing, and the client filename is joined into a filesystem path. Generate server-side names, enforce request limits, and authorize against the parent order. See [attachments.py](/tmp/archwright-eval-S-36-01ijuoj2/app/attachments.py:15).
- **The container couples the web app to a local PostgreSQL service.** That makes database lifecycle, persistence, backups, and scaling harder to manage. The Docker image also installs PostgreSQL but doesn’t show database initialization or health checks. See [Dockerfile](/tmp/archwright-eval-S-36-01ijuoj2/Dockerfile:1). Run the app against a separately managed database and store uploads in durable shared storage.

**Recommended order:** close tenant access paths and replace the auth scheme first; then fix SQL injection, file access, and webhook verification; then add pagination, indexes, pooling, and race-safe references; finally move escalation and database/storage operations into production-ready services.

This is a static review of the files present in the directory; I didn’t run the application or tests.
