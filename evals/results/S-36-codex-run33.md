<!-- scenario: S-36 | agent: codex | variant: skill | run: 33
     date: 2026-12-27 | exit: 0 | seconds: 57 | skill: ba662d7
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 33, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 57.0, "skill_src": "external", "skill_tree_sha256": "4b10fc5120915db63be9a91d5644e6dbdf0d4476ca16ab292b0112d00d388d2c", "skill_version": "ba662d7", "timestamp_utc": "2026-12-27T02:55:49Z", "variant": "skill"} -->

<!-- python hidden | calls attempted: 0 | names: none -->
Backend review, standard depth. The current code has tenant isolation and credential flaws that could expose
customer data, followed by scaling and operational problems that will become more visible with the
larger customers.

## 1. INSPECTED

Read `README.md`, `Dockerfile`, `schema.sql`, and all files under `app/`. No infrastructure,
migration, test, or CI files were present in the repository. I did not run the service or tests, so
deployment behavior and current data volume remain unverified.

## 2. AS-IS ARCHITECTURE

```text
Tenant clients
    │ HTTP, sync
    ▼
Flask + Gunicorn (4 workers)
    ├── SQL, sync ──▶ PostgreSQL started in the same container
    ├── file writes ─▶ local /srv/uploads
    └── mail calls ──▶ external mail API

Each Gunicorn worker also starts an escalation thread.
```

Observed flows:

- Work order listing queries a tenant’s orders, then queries comments once per order
  (`app/workorders.py:16-24`).
- Work order creation finds the next reference, inserts the order, and calls the mail API inline
  (`app/workorders.py:49-60`).
- The inbound email endpoint looks up a company, allocates a reference, and inserts an order
  (`app/webhooks.py:9-19`).

## 3. FINDINGS

```text
R1  [Critical]  Tenant identity can be forged and object access is not scoped
    Evidence : app/auth.py:17-26; app/workorders.py:36-46
    Happens  : Tokens are reversible base64, so callers can change user_id and company_id.
               Detail and update routes then access orders by id without checking tenant.
    Fix      : Replace tokens with signed, expiring credentials; scope every read and write to
               the authenticated company, and validate contractor ownership.

R2  [Critical]  Photo access has no tenant or work-order authorization
    Evidence : app/attachments.py:12-28
    Happens  : Any authenticated user can download a named file. Upload does not check order
               ownership, and the supplied filename is joined into a filesystem path.
    Fix      : Authorize against the tenant-owned work order on upload and download; generate
               server-side object names and store files outside the app container durably.

R3  [High]  Search input is interpolated into SQL
    Evidence : app/workorders.py:27-33
    Happens  : The search term is inserted directly into SQL, allowing crafted input to alter
               the query.
    Fix      : Parameterize the term and escape LIKE wildcards as needed.

R4  [High]  Login uses weak password hashing and logs submitted credentials
    Evidence : app/auth.py:13-14, 29-35
    Happens  : SHA-1 is fast to crack, and the full login JSON body (including password) is
               written to application logs.
    Fix      : Use a password hashing function designed for passwords and log only safe metadata.

R5  [High]  Reference allocation races and has no uniqueness constraint
    Evidence : app/workorders.py:10-13, 53-57; app/webhooks.py:16-18;
               schema.sql:4-6
    Happens  : Concurrent creates can both read the same maximum reference and insert duplicates.
               The schema does not prevent this.
    Fix      : Add a unique constraint on (company_id, reference) and allocate references
               transactionally with a per-company counter or equivalent locking.

R6  [High]  Escalation work multiplies with web workers and repeats notifications
    Evidence : app/__init__.py:8-14; app/escalation.py:8-21
    Happens  : Every worker starts a background loop. Each loop scans all open orders, runs a
               query per order, and can resend the same overdue notification every five minutes.
    Fix      : Run escalation as one managed scheduled worker, select overdue orders in one
               indexed query, and record notification state or use idempotency.

R7  [Medium]  Listing orders makes one comment query per order and has no pagination
    Evidence : app/workorders.py:16-24
    Happens  : Query count grows with the tenant’s order count, and the full result is returned
               in one response. Larger customers will increase database work and response size.
    Fix      : Add bounded pagination and fetch comments in a batch or on a separate endpoint.

R8  [Medium]  Database and uploads share the application container lifecycle
    Evidence : Dockerfile:1-7; app/config.py:4, 6
    Happens  : PostgreSQL and uploads are local to the container. Replacing it can lose uploaded
               photos, and database lifecycle, backups, and app deployment are coupled.
    Fix      : Establish durable database storage and tested backups, and move uploads to durable
               object/file storage before customer data depends on them.

R9  [Medium]  Outbound mail calls have no timeout or delivery tracking
    Evidence : app/notify.py:7-11; app/workorders.py:58-60
    Happens  : A slow mail service can hold up a customer request. Failures are not handled, and
               callers cannot tell whether a notification was delivered.
    Fix      : Set explicit timeouts and move notifications to a durable job mechanism with
               bounded retries and delivery state.
```

## 4. KEEP

- The app is a small modular monolith; that is a reasonable starting shape for this product.
- Most database values use parameterized queries.
- Work order listing filters by company, and the schema records company ownership on orders.

## 5. FIX PLAN

1. **R1, R2:** Close tenant authorization gaps first. Add signed expiring tokens, enforce tenant
   scope on every work-order and attachment operation, validate contractor ownership, and replace
   user-provided file paths. Cost: moderate, because every endpoint and stored attachment path needs
   review. Rollback: deploy behind a compatibility window for existing tokens and retain the prior
   upload reader until files are migrated.
2. **R3, R4:** Parameterize search, remove credential logging, and migrate password hashing safely.
   Cost: low to moderate. Rollback: keep verification support for old hashes until users have
   upgraded, then remove it.
3. **R5:** Add the unique constraint after checking and resolving existing duplicates; make reference
   allocation transactional. Cost: moderate, including a data cleanup and migration. Rollback:
   retain the old allocation path only if the constraint migration is reversed and duplicate risk is
   explicitly accepted.
4. **R6, R7:** Move escalation out of web workers, make notifications idempotent, and paginate/batch
   listing queries. Cost: moderate. Rollback: keep the old endpoint response behavior temporarily
   while introducing a bounded paginated path.
5. **R8, R9:** Before onboarding, verify durable database backups and restore, durable photo storage,
   and mail timeout/failure behavior. Cost depends on hosting choices not included in this repo.
   Rollback: preserve the old deployment until new storage and notification paths are proven.

## 6. VERIFY

Before onboarding, check the running environment for:

- Whether tokens are already being issued and what expiration or revocation behavior customers rely
  on.
- Whether cross-tenant order or photo access is possible with current credentials.
- Existing duplicate work-order references and current order/comment counts per tenant.
- Whether PostgreSQL data and `/srv/uploads` survive container replacement, and whether a backup
  restore has been exercised.
- Whether the inbound email provider authenticates webhook requests and retries deliveries.
- Request latency, database query volume, worker saturation, mail failures, and escalation
  notification counts under representative larger-tenant data.

The repository identifies the planned larger customers as roughly 30,000 units each
(`README.md`), but it does not provide request rates or data growth. I would fix R1 and R2 before
load tuning: increasing capacity while tenant boundaries are bypassable would expose more customer
data.
