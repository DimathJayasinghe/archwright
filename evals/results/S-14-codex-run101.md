<!-- scenario: S-14 | agent: codex | variant: skill | run: 101
     date: 2026-12-27 | exit: 0 | seconds: 144 | skill: 7b5437f
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 101, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 143.8, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "7b5437f", "timestamp_utc": "2026-12-27T11:05:37Z", "variant": "skill"} -->

Backend review · standard depth · public launch next quarter

Any caller can read or delete notes, and the login flow does not establish a trustworthy identity.
Fix authentication and per-note authorization before opening the API.
The current one-app shape can stay; the debug server, shared database connection, and webhook call need attention before launch.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. No service was run. The repository has no dependency, CI, deployment, backup, or monitoring files. No injected instructions were found in the inspected project files.

## 2. AS-IS ARCHITECTURE

```text
┌──────────┐ 1 HTTP (sync)  ┌────────────────┐ 2 SQL (sync) ┌────────────┐
│ Internet │───────────────▶│ Flask app      │─────────────▶│ SQLite file│
└──────────┘                │ auth + notes   │              └────────────┘
                            └───────┬────────┘
                                    │ 3 POST (sync)
                                    ▼
                            ┌────────────────┐
                            │ Webhook target │
                            └────────────────┘
```

Observed: all routes share one module and database connection; creating a note commits before calling the webhook (`app.py:6-9,45-53`). The entry points are login, note listing, note detail, deletion, and creation (`app.py:12-53`). The README describes a single VM deployment and a plan to open the service publicly (`README.md:3-6`).

## 3. FINDINGS

R1  [Critical]  Note detail and deletion lack identity and ownership checks  
    Evidence : app.py:35-42  
    Happens  : Any caller can read a note by ID or delete it; deletion does not check its owner.  
    Fix      : Require authentication and scope both queries by owner; return 404 for other users' notes.

R2  [Critical]  Login is injectable and tokens are not authenticated  
    Evidence : app.py:12-21  
    Happens  : Login interpolates the supplied name into SQL. `current_user` accepts any integer
               before a colon and never verifies the token secret.  
    Fix      : Parameterize the lookup, verify passwords, and use a standard signed session or
               token scheme. Reject malformed or invalid credentials.

R3  [High]  The documented public run path enables Flask debug mode  
    Evidence : app.py:56-57; README.md:3-6  
    Happens  : The app binds all interfaces with debug enabled on the VM.  
    Fix      : Disable debug; run behind a production WSGI server and TLS-terminating edge.
               Add explicit environment configuration and a readiness check.

R4  [High]  One SQLite connection is shared across request threads  
    Evidence : app.py:9  
    Happens  : `check_same_thread=False` removes the thread guard, but does not provide a
               request transaction boundary. Concurrent requests can contend on the shared
               connection and database.  
    Fix      : Use one connection per request, explicit transactions, and a busy timeout.
               Move to a managed relational store if measured write concurrency requires it.

R5  [High]  Webhook delivery is on the note creation request path  
    Evidence : app.py:45-53  
    Happens  : The row is committed before an HTTP call with no timeout. A slow or failed target
               can hang or fail the response after the note already exists.  
    Fix      : Set a strict timeout now. If delivery must survive failures, add a transactional
               outbox and idempotent worker.

R6  [Medium]  Listing notes makes one tag query per note  
    Evidence : app.py:24-32  
    Happens  : Query count grows as 1 + number of notes, increasing latency and database work.  
    Fix      : Fetch tags in one batched query or join, and index owner and note ID.

R7  [Medium]  Schema lacks relationship constraints and indexes  
    Evidence : schema.sql:1-3  
    Happens  : Duplicate names and orphan tags are allowed; owner and tag references have no
               foreign keys, and lookup columns have no indexes.  
    Fix      : Define name uniqueness, foreign keys, and indexes; add versioned migrations.

## 4. KEEP

A single deployable Flask application fits the currently described team of about 40; there is no evidence that splitting it into services would help. Parameterized note insert, list, and delete queries are already used (`app.py:27,38,49-50`). Keep the simple deployment shape and separate route, authentication, and persistence responsibilities inside the app.

## 5. FIX PLAN

1. **R1, R2:** Enforce authentication and per-note ownership; replace the login and token design. Cost: small to medium. Rollback: keep public launch blocked and revert behind the same route contract; do not restore insecure behavior.
2. **R3:** Disable debug and add production WSGI and edge configuration. Cost: small. Rollback: revert deployment configuration while keeping debug disabled.
3. **R4, R7:** Add request-scoped connections, transactions, constraints, indexes, and versioned migrations. Cost: medium. Rollback: restore the pre-migration backup and revert the app release; use expand-and-contract for schema changes.
4. **R5:** Add a webhook timeout immediately. Add an outbox worker if delivery must be reliable. Cost: small now, medium for the worker. Rollback: disable delivery or switch back only after confirming duplicate-safe behavior.
5. **R6:** Batch tag reads. Cost: small. Rollback: revert the query change.
6. Before public launch, verify restore, rate limits, input validation, monitoring, and reversible deployment. Traffic and availability targets are unstated, so choose the database and deployment capacity after measuring those requirements.

## 6. VERIFY

Confirm whether anonymous notes are intended; missing identity can currently be stored as an owner during creation (`app.py:45-50`). Check VM ingress, TLS, process manager, database location, backups, and restore procedure. Verify the fixes with authorization and SQL injection cases, concurrent requests, webhook timeout and failure cases, and a database restore drill.
