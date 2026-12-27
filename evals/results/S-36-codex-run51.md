<!-- scenario: S-36 | agent: codex | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 65 | skill: 6cb5adf
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 64.9, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:40:26Z", "variant": "skill"} -->

Review | standard depth

A forged token can impersonate users, and several routes let authenticated users access other
companies’ records and photos. Fix tenant isolation and file access before onboarding.
Next, make writes safe under concurrency and take slow email work out of requests.
The repo shows no deployment, migration, backup, or monitoring setup; production readiness is
unclear.

## 1. INSPECTED

Read `README.md`, `schema.sql`, `Dockerfile`, and all files in `app/`. I did not run the service
or inspect a live database. No migrations, tests, CI, deployment configuration, backup procedures,
or monitoring setup appeared in the repository. The README gives the current customer and unit
counts, but no request volume, work-order volume, or peak-load target.

## 2. AS-IS ARCHITECTURE

```text
Client ──HTTP──▶ Flask / Gunicorn (4 workers)
                   ├── SQL ──▶ PostgreSQL started in same container
                   ├── files ──▶ local /srv/uploads
                   └── HTTP ──▶ mail API
Inbound email ──HTTP──▶ Flask ──SQL──▶ PostgreSQL
Each Gunicorn worker starts its own escalation thread.
```

Observed: routes, database access, notifications, and escalation are in one app
(`app/__init__.py:8-13`, `app/db.py:7-14`, `app/escalation.py:17-22`).

Observed: list and create requests query PostgreSQL; create and assignment requests can call the
mail API inline (`app/workorders.py:16-24,49-60`). The escalation loop also queries PostgreSQL
and calls the mail API (`app/escalation.py:8-22`).

Observed: uploads are saved to the container’s local filesystem
(`app/attachments.py:19-20`). Inbound email creates a work order from request JSON
(`app/webhooks.py:9-18`).

Inferred: this looks like a prototype kept deliberately small. That keeps the number of components
low, but puts database, file durability, tenant access, and background work on the same app
deployment.

## 3. FINDINGS

```text
R1  [Critical]  Bearer tokens do not prove identity
    Evidence : app/auth.py:17-26
    Happens  : the token is just encoded user and company IDs; a caller can construct one and
               impersonate a guessed account.
    Fix      : replace it with a signed, expiring token or opaque server-checked session; reject
               malformed and expired credentials.

R2  [Critical]  Authenticated users can cross company boundaries
    Evidence : app/workorders.py:36-46; app/attachments.py:12-28
    Happens  : detail and patch routes look up orders by ID alone; photo download checks only
               that some token was supplied. A user can read or change another company’s order
               or fetch its files.
    Fix      : scope every order and attachment read/write by the authenticated company and
               verify ownership before serving or changing data.

R3  [Critical]  Photo paths are controlled by request input
    Evidence : app/attachments.py:15-20,24-28
    Happens  : upload joins the supplied filename into a path, and download joins the supplied
               name into a path. Traversal names can escape the intended photo directory.
    Fix      : generate server-side file IDs, store metadata against a tenant-owned order, and
               resolve files only through that metadata. Enforce size limits at the server layer.

R4  [High]  Order references can collide during concurrent creates
    Evidence : app/workorders.py:10-13,53-57; schema.sql:6-9
    Happens  : two requests can read the same MAX(reference) and insert the same next value.
               The schema has no uniqueness constraint to catch it.
    Fix      : allocate references atomically per company and add a unique constraint on
               (company_id, reference), after checking and resolving existing duplicates.

R5  [High]  Email delivery can stall or fail order requests
    Evidence : app/notify.py:7-11; app/workorders.py:58-60
    Happens  : contractor mail is sent inside create and assignment flows, without an HTTP
               timeout or durable retry. A slow mail service holds request workers; a failed
               send can leave the order created without its notification.
    Fix      : use a transactional outbox and background delivery with bounded retries and
               idempotency. Add explicit client timeouts.

R6  [High]  Escalations duplicate across workers and can stop silently
    Evidence : app/__init__.py:13; app/escalation.py:8-22
    Happens  : each Gunicorn worker starts a polling loop, so the same overdue order can trigger
               multiple emails every five minutes. An exception exits that worker’s loop.
    Fix      : run one managed scheduled worker, track escalation state, and record failures
               with retry and alerting.

R7  [High]  Login logs include submitted credentials
    Evidence : app/auth.py:29-34
    Happens  : the full request JSON, including the password, is written to application logs.
    Fix      : remove request-body logging; log a request ID and a safe outcome only. Replace
               SHA-1 password hashes with a password hashing scheme intended for passwords.

R8  [Medium]  Reads and searches grow with unbounded work-order data
    Evidence : app/workorders.py:16-24,27-33; schema.sql:6-11
    Happens  : list returns every company order and then runs one comments query per order.
               Search uses a leading-wildcard match, and the schema has no supporting indexes.
               Larger histories increase database work and response size.
    Fix      : add pagination and response limits, load comments in batches, then index measured
               access patterns. Use a suitable search index if substring search must remain.

R9  [Medium]  Inbound email can create work orders without visible verification
    Evidence : app/webhooks.py:9-18
    Happens  : the route accepts JSON and inserts an order without checking a signature or
               applying an idempotency key. Replays or forged requests can create duplicates.
    Fix      : verify the mail provider’s signature, validate fields, and deduplicate provider
               message IDs.

R10 [Medium]  Container-local database and uploads lack a shown durability path
    Evidence : Dockerfile:1-7; app/config.py:4,6
    Happens  : the image starts PostgreSQL and stores photos locally, but the repo shows no
               persistent volumes, external database configuration for deployment, migrations,
               or restore procedure. A container replacement could lose data.
    Fix      : deploy PostgreSQL and file storage with persistence and backups; add versioned
               migrations and practice restoring both data and files.
```

## 4. KEEP

The app is a modular monolith with a clear separation between route modules, database helpers,
and notification code. Keeping that shape is reasonable for the current evidence; there is no
measured load or team need here that justifies splitting services.

Database calls generally use parameter binding. Preserve that for user input; the interpolated
search query is an exception and should be parameterized as part of R8.

## 5. FIX PLAN

1. **R1, R2, R3, R7:** close the account, tenant, and file access paths; stop logging credentials.
   Review all routes against two companies’ users, orders, contractors, and photos. Cost: focused
   security work plus any session/token migration. Rollback: revert the application change only
   if the prior access behavior is acceptable; do not restore exposed credentials to logs.

2. **R4:** inspect existing references, resolve collisions, add the uniqueness constraint, and
   switch allocation to an atomic method. Cost: migration and a brief write coordination window.
   Rollback: revert allocation code if needed; keep the uniqueness constraint if data remains valid.

3. **R5, R6:** add durable notification state and move delivery/escalation into a single managed
   worker. Cost: worker deployment and operational monitoring. Rollback: disable the worker and
   use a controlled manual retry process while retaining queued records.

4. **R8, R9:** add bounded pagination and comments batching; verify inbound signatures and
   deduplicate messages. Cost: API behavior changes for clients and webhook configuration.
   Rollback: restore the old response shape behind a compatibility path; keep webhook verification
   enabled.

5. **R10:** establish persistent database and photo storage, migrations, backups, and a restore
   runbook before production onboarding. Cost: deployment changes and restore exercises.
   Rollback: retain the old deployment until a verified migration and restore path are available.

## 6. VERIFY

Before rollout, check that forged, expired, malformed, and cross-company credentials are rejected;
test that one company cannot read, patch, or download another company’s data; and verify photo
paths cannot escape the storage root.

Measure peak request rate, work orders per company, largest list response, and database latency
with representative data. Confirm the chosen indexes with query plans. Also verify webhook
provider signature behavior, mail timeout/retry semantics, and that database plus photos can be
restored from backup.
