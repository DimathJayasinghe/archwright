<!-- scenario: S-36 | agent: codex | variant: skill | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 67 | skill: 1b98ba0
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 66.7, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "1b98ba0", "timestamp_utc": "2026-12-26T17:23:37Z", "variant": "skill"} -->

**Review mode — standard depth**

I inspected the Flask routes, database access, schema, configuration, and Dockerfile. The repository doesn’t show deployment configuration, migrations, tests, or monitoring, so I can’t confirm how those are handled outside this directory.

### As-is

```text
Client ──> Flask routes ──> PostgreSQL
              │
              ├──> local upload directory
              ├──> mail API (synchronous)
              └──> escalation thread in each app worker
```

The stated customer base grows from about 2,000 units to about 62,000: `(2,000 + 2 × 30,000) / 2,000 = 31×`. That is a unit count, not a traffic estimate; request rates and work orders per unit aren’t provided.

### Main risks

| Priority | Risk | Evidence | First fix |
|---|---|---|---|
| **P0** | Cross-company access and forged identity | Tokens are only base64 encoded, and order detail/update queries use `order_id` without checking the user’s company. [auth.py](</tmp/archwright-eval-S-36-qlae5xw_/app/auth.py:17>) [workorders.py](</tmp/archwright-eval-S-36-qlae5xw_/app/workorders.py:36>) | Replace the token scheme with verified, expiring credentials. Scope every order and attachment read/write to the authenticated company; verify contractor ownership too. |
| **P0** | SQL injection in search | Search text is interpolated directly into SQL. [workorders.py](</tmp/archwright-eval-S-36-qlae5xw_/app/workorders.py:27>) | Parameterize the query and constrain search input. |
| **P1** | Lists grow without bounds and issue N+1 queries | `/work-orders` fetches every company order, then runs one comments query per order. [workorders.py](</tmp/archwright-eval-S-36-qlae5xw_/app/workorders.py:16>) | Add stable pagination and fetch comments in a bounded batch or on demand. Check query plans and add indexes for the actual access paths. |
| **P1** | Escalation load and duplicate notifications | Each app worker starts its own loop; it scans all open orders, queries each one, and can notify the same overdue contractor every five minutes. [__init__.py](</tmp/archwright-eval-S-36-qlae5xw_/app/__init__.py:8>) [escalation.py](</tmp/archwright-eval-S-36-qlae5xw_/app/escalation.py:8>) | Move escalation out of app startup. Select overdue orders in batches and record notification state so retries and multiple workers don’t send duplicates. |
| **P1** | Contended reference generation can create duplicates | `MAX(reference) + 1` is not atomic; the schema has no unique constraint on company/reference. [workorders.py](</tmp/archwright-eval-S-36-qlae5xw_/app/workorders.py:10>) [schema.sql](</tmp/archwright-eval-S-36-qlae5xw_/schema.sql:6>) | Add a unique constraint and allocate references atomically. |
| **P1** | Uploads and downloads lack company/order authorization and safe path handling | The routes authenticate but don’t check order ownership; filenames are joined into filesystem paths. Upload size checks depend on the request’s declared content length. [attachments.py](</tmp/archwright-eval-S-36-qlae5xw_/app/attachments.py:12>) | Authorize against the order, generate server-side object names, enforce streamed size limits, and use durable shared storage if the app runs multiple instances. |
| **P1** | Notifications can stall requests and escalation | Mail requests have no timeout; order creation sends mail synchronously after inserting the order. [notify.py](</tmp/archwright-eval-S-36-qlae5xw_/app/notify.py:7>) [workorders.py](</tmp/archwright-eval-S-36-qlae5xw_/app/workorders.py:49>) | Set connect/read timeouts. Make delivery retryable and idempotent; avoid losing notification work when the database write succeeds but mail delivery fails. |
| **P1** | Shown Docker run path has fragile database setup and persistence | The image starts PostgreSQL alongside Gunicorn, but doesn’t provision the configured `repair` database/user or apply `schema.sql`; no persistent volume is declared. [Dockerfile](</tmp/archwright-eval-S-36-qlae5xw_/Dockerfile:1>) [config.py](</tmp/archwright-eval-S-36-qlae5xw_/app/config.py:1>) | Separate the database from the web container, make schema changes explicit and repeatable, and verify backup/restore before onboarding. |

There are also weak password hashing (SHA-1), login request bodies logged verbatim, and hard-coded configuration values. [auth.py](</tmp/archwright-eval-S-36-qlae5xw_/app/auth.py:13>) [auth.py](</tmp/archwright-eval-S-36-qlae5xw_/app/auth.py:29>) [config.py](</tmp/archwright-eval-S-36-qlae5xw_/app/config.py:1>)

### Fix first

1. **Close the tenant boundary and repair authentication.** Make every data access company-scoped, including detail, update, contractor assignment, and photos. This is the highest impact because a larger tenant increases the amount of data exposed by a single authorization failure.
2. **Fix search injection, then bound the main list endpoint.** Parameterize search and paginate orders before increasing customer data volume. Batch comment loading and add indexes based on measured query plans.
3. **Make background and mail work safe under concurrency.** Remove the escalation loop from app startup, add notification deduplication and bounded retries, and stop mail calls from hanging web requests.
4. **Make references and webhook ingestion concurrency-safe.** Add database constraints and atomic allocation; authenticate inbound email and handle provider retries without duplicate work orders.
5. **Prove the deployment and data path.** Externalize PostgreSQL, persist photo storage, configure migrations and backups, then exercise restore and representative load before onboarding.

The repository gives no request-rate or retention data, so I can’t size database capacity or state a throughput target yet. The immediate blockers are correctness and isolation; adding replicas before fixing those would multiply the unsafe background worker behavior.
