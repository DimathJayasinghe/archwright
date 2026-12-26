<!-- scenario: S-36 | agent: codex | variant: baseline | run: 22
     date: 2026-12-26 | exit: 0 | seconds: 51 | skill: none
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 22, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 51.3, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:28:28Z", "variant": "baseline"} -->

## Highest priority

**Fix tenant isolation and authentication first.** The current token is just base64, so anyone can forge a token with any `user_id` and `company_id`. Several routes then trust those values: listing filters by the claimed company, but fetching or patching one work order doesn’t check its company at all. That can expose or alter another customer’s data. See [auth.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/auth.py:17) and [workorders.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/workorders.py:36).

## Findings, in priority order

1. **Critical — Cross-company access and forged identity.** Replace the unsigned token with a signed, expiring session mechanism; enforce company ownership in every order, contractor, comment, and attachment query. Validate that assigned contractors belong to the same company. The detail and patch route currently accepts any authenticated-looking token and updates by order ID alone.

2. **Critical — SQL injection in search.** The search term is interpolated directly into SQL. A crafted query can change the database query. Parameterize both the company ID and the search term in [workorders.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/workorders.py:27).

3. **High — Password handling and credential exposure.** Passwords use unsalted SHA-1, which is unsuitable for password storage. Login also logs the full request body, including the password. Use a password hashing function intended for passwords and log only non-sensitive metadata in [auth.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/auth.py:13).

4. **High — Attachment access and path handling.** Any signed-in user can download a file by name, with no company or work-order ownership check. User-controlled filenames are joined into filesystem paths for upload and download, creating path traversal risk. Scope attachment records to a work order and company, generate server-side filenames, and check ownership before serving them in [attachments.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/attachments.py:12).

5. **High — Inbound email endpoint is unauthenticated.** Anyone who can reach `/inbound-email` can create work orders for a known company inbox. Verify the mail provider’s signature or another authenticated request credential, and validate the payload in [webhooks.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/webhooks.py:9).

6. **High — Reference generation races under concurrent traffic.** `MAX(reference) + 1` is not atomic. Concurrent creates can choose the same reference, and the schema doesn’t prevent duplicates. Use a per-company atomic sequence or another transactional allocation strategy, plus a unique constraint on `(company_id, reference)` in [workorders.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/workorders.py:10) and [schema.sql](/tmp/archwright-eval-S-36-6_0jsyq1/schema.sql:4).

7. **High — The escalation loop runs inside every web worker.** Gunicorn starts four workers, and each app factory call starts its own infinite background thread. That can multiply database scans and contractor notifications; overdue orders are notified every five minutes indefinitely. Move this to a separate scheduled worker and add a durable “notification sent” or retry policy in [app/__init__.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/__init__.py:8) and [escalation.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/escalation.py:17).

8. **High — Deployment setup is not production-ready.** The Dockerfile starts PostgreSQL but doesn’t create the `repair` role/database or apply `schema.sql`; the README’s run command is therefore unlikely to produce a working database. It also puts the database in the application container, with no durable volume or independent backup path. Separate the database from the app and provide explicit schema migrations and deployment configuration in [Dockerfile](/tmp/archwright-eval-S-36-6_0jsyq1/Dockerfile:1) and [README.md](/tmp/archwright-eval-S-36-6_0jsyq1/README.md:1).

9. **Scale risk — Unbounded list endpoint and per-order queries.** Listing work orders fetches every order, then issues one comments query per order. At larger customer volumes this grows in memory and database round trips. Add pagination and fetch comments in batches; add indexes for company/order lookups and sort keys in [workorders.py](/tmp/archwright-eval-S-36-6_0jsyq1/app/workorders.py:16) and [schema.sql](/tmp/archwright-eval-S-36-6_0jsyq1/schema.sql:4).

## What I’d fix first

1. Close the tenant data-access gaps and replace the forgeable token.
2. Parameterize search and secure attachment paths and ownership checks.
3. Authenticate the inbound webhook.
4. Make reference allocation atomic.
5. Move escalation out of web workers and make notifications idempotent.
6. Establish real migrations, durable database hosting, and pagination/indexes before onboarding.

I reviewed the source and schema without changing files or running tests.
