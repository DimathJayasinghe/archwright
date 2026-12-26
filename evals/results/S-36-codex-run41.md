<!-- scenario: S-36 | agent: codex | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 59 | skill: 011ba06
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 58.7, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:09Z", "variant": "skill"} -->

Backend review. The first blocker is tenant isolation: anyone can forge the identity token, and several endpoints don’t check that the requested work order belongs to the caller’s company. Fix that before onboarding customers.

## 1. INSPECTED

Read `README.md`, `CONTRIBUTING.md`, `Dockerfile`, `schema.sql`, and all files in `app/`. No tests, deployment manifests, migrations, metrics, or backup configuration were present. I did not run the service or tests.

The repository has no existing graphify output. The environment is read-only, so I could not generate one.

## 2. AS-IS ARCHITECTURE

```text
Tenant ──HTTP──▶ Flask/Gunicorn workers ──SQL──▶ PostgreSQL
                         │
                         ├── local disk for photos
                         ├── synchronous mail API calls
                         └── one in-process escalation loop per app start
```

Login reads a user and returns a token. The token is only base64 encoded. Work-order listing filters by the token’s company ID, but individual work-order reads and updates do not. Photo access requires a token but does not check the photo’s company. Inbound email creates work orders without an evident authentication check.

## 3. FINDINGS

```text
R1  [Critical]  Tenant identity is forgeable and object access is not scoped
    Evidence : app/auth.py:17-26; app/workorders.py:36-46
    Happens  : a caller edits the base64 token or requests another tenant's order ID
    Fix      : use signed, expiring tokens; enforce company ownership in every read and write

R2  [Critical]  Photo download can expose files outside the upload directory
    Evidence : app/attachments.py:24-28
    Happens  : any authenticated caller supplies a path in the name parameter to send_file
    Fix      : store attachment IDs and metadata; resolve only authorized files by ID

R3  [High]  Search builds SQL using untrusted input
    Evidence : app/workorders.py:27-33
    Happens  : a search term changes the SQL query and can bypass intended filtering
    Fix      : bind the search term as a parameter and keep tenant filtering in the query

R4  [High]  Photo upload accepts unsafe names and lacks order ownership checks
    Evidence : app/attachments.py:12-21
    Happens  : a caller uploads against another order; filename paths can escape its folder
    Fix      : verify order ownership, generate server-side names, and enforce actual file size

R5  [High]  Work-order references race under concurrent creates
    Evidence : app/workorders.py:10-13, 49-57; schema.sql:6-9
    Happens  : concurrent requests read the same MAX(reference) and issue duplicate references
    Fix      : allocate references atomically per company and add a unique company/reference constraint

R6  [High]  Escalation sends repeated notices and multiplies with worker count
    Evidence : app/__init__.py:8-14; app/escalation.py:8-21
    Happens  : each worker starts a loop; every overdue open order is notified every five minutes
    Fix      : move escalation to one scheduled worker and record an idempotent notification state

R7  [Medium]  Listing is unbounded and performs one comments query per order
    Evidence : app/workorders.py:16-24; schema.sql:10-11
    Happens  : larger tenants fetch all orders, then incur an additional query per order
    Fix      : paginate and bound results; fetch comments in a batch; add indexes for access paths

R8  [High]  PostgreSQL runs in the same container as the web process
    Evidence : Dockerfile:1-7
    Happens  : web and database share lifecycle and local state; scaling web replicas duplicates DB
    Fix      : use a managed or separately operated PostgreSQL service with backups and restore checks

R9  [High]  Password hashing is SHA-1 and tokens have no signature or expiry
    Evidence : app/auth.py:13-18, 21-26
    Happens  : stolen password hashes are cheap to crack; tokens can be forged and remain valid
    Fix      : use a password hashing scheme designed for passwords and signed, expiring credentials
```

## 4. KEEP

The database calls generally use bound parameters, foreign keys exist for core relationships, and the current single Flask service is a reasonable starting point. Keep the service shape while fixing isolation, database constraints, and work scheduling.

## 5. FIX PLAN

1. **R1, R2, R4, R9:** Replace token handling, scope every object operation to the caller’s company, and secure attachment storage and retrieval. Cost: moderate; touches auth and API behavior. Rollback: deploy behind a compatibility flag only if old clients require it; otherwise revert the release.
2. **R3:** Parameterize search and retain company scoping. Cost: small. Rollback: revert the query change.
3. **R5:** Add the unique constraint and an atomic per-company reference allocator. Cost: moderate; existing duplicates must be identified and resolved before adding the constraint. Rollback: remove the allocator change and constraint if deployment fails.
4. **R6:** Move escalation out of web workers and persist notification state for idempotency. Cost: moderate. Rollback: disable the scheduled worker while retaining the current process temporarily.
5. **R7:** Add pagination, batch comment loading, and indexes based on real query plans. Cost: moderate. Rollback: restore the prior endpoint behavior and remove unused indexes.
6. **R8:** Separate PostgreSQL from the app container, then verify backup and restore procedures. Cost: significant operational work. Rollback: keep a tested database migration/cutover plan and switch the app back only if data writes remain consistent.

## 6. VERIFY

Before onboarding, verify that tenant-boundary checks cover every endpoint, including inbound email and attachments. Check real row counts and query plans for large tenants, confirm duplicate references are absent, and measure escalation behavior with multiple web workers. Also confirm where production data lives, how it is backed up, and whether a restore has been tested.
