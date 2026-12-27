<!-- scenario: S-14 | agent: codex | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 55 | skill: 756f847
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 54.8, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:33:30Z", "variant": "skill"} -->

Public launch readiness is blocked by debug mode and broken authentication and authorization.
Any caller can access or delete notes by ID; login also builds SQL from user input.
Fix the security boundary first, then make persistence and webhook delivery recoverable.

## 1. INSPECTED

Read `README.md`, `app.py`, and `schema.sql`. The README describes one Flask process and one SQLite
file, deployed by copying the app to a VM. No tests, dependencies, migrations, deployment config,
backup procedure, or operations documentation are present. I did not run the app or tests.

## 2. AS-IS ARCHITECTURE

```text
Client
  │ HTTP, sync
  ▼
Flask process ── SQL, sync ──▶ SQLite file
  │
  └── HTTP POST, sync ───────▶ Webhook
```

Login queries SQLite and returns a token assembled from a user ID and a hard-coded secret
(`app.py:12-16`). Note listing filters by owner, but note-by-ID reads and deletes do not
(`app.py:24-42`). Note creation writes to SQLite, then calls the webhook before returning
(`app.py:45-53`).

## 3. FINDINGS

```text
R1  [Critical]  Flask debug mode is enabled on the public listener
    Evidence : app.py:56-57
    Happens  : the app binds to all interfaces with debug=True; the interactive debugger can expose
               sensitive details and may allow code execution if reachable.
    Fix      : disable debug mode in production and serve through a production WSGI server.

R2  [Critical]  Authentication tokens are forgeable
    Evidence : app.py:7, app.py:16, app.py:19-21
    Happens  : the token is an unsigned user ID plus a hard-coded secret, and current_user parses
               only the ID without validating the secret. A caller can claim another user's ID.
    Fix      : use a standard signed session or token flow, move secrets out of source, and reject
               missing or invalid credentials on protected routes.

R3  [Critical]  Note-by-ID endpoints expose and delete other users' data
    Evidence : app.py:35-42
    Happens  : GET and DELETE select by note ID alone. Any caller who knows or guesses an ID can
               read or delete that note, regardless of its owner.
    Fix      : scope both operations to the authenticated owner and return 404 when no owned note
               matches.

R4  [Critical]  Login is vulnerable to SQL injection
    Evidence : app.py:14-16
    Happens  : the supplied name is interpolated into SQL. Crafted input can alter the query and
               bypass or change login behavior.
    Fix      : use a parameterized query and validate the request body.

R5  [High]  Webhook latency and failure are coupled to note creation
    Evidence : app.py:52-53
    Happens  : the synchronous POST has no timeout or error handling and runs after the note commits.
               A slow webhook can tie up requests; a failed response can make clients retry a write
               that already succeeded.
    Fix      : set a short timeout and define failure behavior. If delivery must be reliable, record
               an outbox event in the same transaction and deliver it asynchronously with
               idempotency.

R6  [High]  The single SQLite file and VM are an unmitigated failure point
    Evidence : README.md; app.py:9
    Happens  : the process opens one local database file, and no backup, restore, or failover
               procedure is documented. VM or disk loss can take the service and its data with it.
    Fix      : establish automated backups and a tested restore before launch; choose a
               multi-instance-capable database if availability or write concurrency requires it.

R7  [Medium]  Public traffic has no visible input or abuse controls
    Evidence : app.py:14, app.py:48-50; no rate-limit or request-size configuration in inspected files
    Happens  : malformed or oversized requests can trigger errors or consume resources, and login
               and writes have no visible throttling.
    Fix      : validate JSON and field sizes, cap request bodies, and add per-IP and per-account
               rate limits with consistent client errors.

R8  [Medium]  Schema constraints and query support are missing
    Evidence : schema.sql:1-3
    Happens  : ownership and tag relationships have no foreign keys or NOT NULL constraints, and
               owner/note lookup indexes are not declared. Invalid rows can persist and list queries
               can slow as data grows.
    Fix      : add constraints and indexes through versioned migrations; enable and verify SQLite
               foreign-key enforcement if retaining SQLite.
```

## 4. KEEP

A single service is a reasonable starting shape for a notes product at the documented team size.
The list query and note insert use SQL parameters (`app.py:27`, `app.py:49-50`). Keep the simple
deployment model until measured traffic, write contention, or availability needs justify a change.

## 5. FIX PLAN

1. **R1:** Turn off debug mode and use a production WSGI server. Cost: small deployment change.
   Rollback: revert the server command/configuration, while keeping debug disabled on public traffic.
2. **R2, R3, R4:** Replace the homemade token handling, parameterize login, and enforce ownership on
   every note operation. Cost: an auth change and client migration if token format changes.
   Rollback: deploy behind a controlled release switch; do not restore the exposed routes.
3. **R5:** Add webhook timeout and explicit failure behavior; use a transactional outbox if delivery
   must survive failures. Cost: more delivery state and worker operations. Rollback: disable webhook
   delivery while retaining committed notes and queued events.
4. **R6:** Automate backups and perform a restore drill. Decide whether SQLite remains suitable using
   expected concurrency and recovery targets. Cost: backup storage and operational practice.
   Rollback: restore the prior deployment after validating a backup; preserve the new backup.
5. **R7, R8:** Add request limits, validation, schema migrations, constraints, and indexes.
   Cost: migration and compatibility work. Rollback: use expand-and-contract migrations and retain
   the previous application release until the migrated schema is verified.

## 6. VERIFY

Before public traffic, verify that debug mode is off; invalid credentials fail; one user cannot read
or delete another user’s notes; and SQL-like login input cannot change query behavior. Exercise
webhook timeouts and failures, confirm client retries do not create confusing duplicate outcomes,
and restore the SQLite data from backup. Also confirm request-size and rate limits, migration
rollback behavior, and actual expected peak concurrency.
