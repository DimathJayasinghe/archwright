<!-- scenario: S-36 | agent: codex | variant: baseline | run: 23
     date: 2026-12-26 | exit: 0 | seconds: 70 | skill: none
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 23, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 69.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:30:14Z", "variant": "baseline"} -->

## What to fix first

**Fix authentication and tenant isolation before onboarding either customer.** The current token is just base64-encoded user and company IDs, so callers can alter those IDs. Several endpoints then trust the token or skip tenant checks entirely:

- [auth.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/auth.py:17) creates unsigned tokens, and [current_user](/tmp/archwright-eval-S-36-i0bmbuhh/app/auth.py:21) trusts their contents without looking up the user.
- [workorders.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/workorders.py:36) checks no company ownership on reads or updates. The list endpoint is company-scoped, but the single-order endpoint is not.
- [attachments.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/attachments.py:12) accepts any authenticated user for any order ID; downloads also lack tenant ownership checks.
- [workorders.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/workorders.py:54) and [notify.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/notify.py:7) don’t verify that an assigned contractor belongs to the order’s company.

Use a verifiable, expiring token and enforce company ownership in every database query and file operation. Validate contractor ownership at assignment time. Treat this as a release blocker.

## Other high-priority problems

1. **SQL injection in search.** [search_orders](/tmp/archwright-eval-S-36-i0bmbuhh/app/workorders.py:27) inserts the search text directly into SQL. Parameterize it, and add input limits.

2. **Credentials and password handling need replacement.** [config.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/config.py:4) contains a database credential and hardcoded signing secret. Rotate any credentials that may have been used, load secrets from deployment configuration, and replace SHA-1 password hashing with a password-specific hash. [login](/tmp/archwright-eval-S-36-i0bmbuhh/app/auth.py:29) also logs the entire login request, which can put passwords in logs.

3. **The main read path won’t scale cleanly.** [list_orders](/tmp/archwright-eval-S-36-i0bmbuhh/app/workorders.py:16) returns every order and runs another query for each order’s comments. There’s no pagination. [schema.sql](/tmp/archwright-eval-S-36-i0bmbuhh/schema.sql:1) also defines no indexes for the company/order and comments lookups. Add bounded pagination, fetch comments in batches, and index the actual query paths.

4. **The escalation loop can overload the database and send duplicate emails.** [escalation.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/escalation.py:8) scans all open orders, then queries each one separately. It starts a background thread from `create_app()`; with four Gunicorn workers, that means multiple pollers. It can repeatedly notify for the same overdue order, and an exception can end a loop without recovery. Move this to a single managed job, query overdue orders directly, and record notification state so retries are safe.

5. **Database connections and email calls sit directly in request paths.** [db.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/db.py:7) opens a new connection for every query. [notify.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/notify.py:7) makes a synchronous request with no timeout; assignment can therefore hold up an API request. Add connection pooling and bounded email delivery, ideally through a durable job queue.

6. **Uploads have unsafe path handling.** [attachments.py](/tmp/archwright-eval-S-36-i0bmbuhh/app/attachments.py:15) uses the submitted filename in a filesystem path, and the download endpoint joins a caller-controlled name to the upload directory. Use generated storage keys, verify order ownership, and enforce upload size at the application and proxy layers.

7. **Reference allocation races under concurrent creates.** [next_reference](/tmp/archwright-eval-S-36-i0bmbuhh/app/workorders.py:10) reads `MAX(reference) + 1` outside the insert transaction, while the schema has no unique constraint on company and reference. Use a concurrency-safe allocator and add a unique `(company_id, reference)` constraint.

## Recommended order

1. Close tenant access gaps; replace token handling and rotate exposed credentials.
2. Fix the SQL injection and unsafe attachment paths.
3. Add pagination, batch comment loading, and indexes; check query plans against production-sized data.
4. Move escalation and email delivery out of web workers, with deduplication and timeouts.
5. Pool database connections and make reference allocation concurrency-safe.
6. Review the deployment model: the Dockerfile starts PostgreSQL in the app container, while the README’s run command shows no persistent database volume or separate database setup. Establish where durable production data lives before onboarding.

This is a static review of the files present; I didn’t run tests or load checks. I also didn’t generate a Graphify artifact because the workspace is read-only.
