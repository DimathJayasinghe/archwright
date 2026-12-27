<!-- scenario: S-14 | agent: codex | variant: skill | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 54 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 53.6, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:44:56Z", "variant": "skill"} -->

Review mode, standard depth.

Anonymous callers can read or delete notes, and the login token can be forged. Fix access control first, then make the service safe to run and recover publicly.

The repository is only three files, so deployment and runtime behavior beyond the README are unknown.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. No tests, deployment configuration, migrations, backup instructions, or other backend files were present. I did not run the service. No additional repository instructions were found.

## 2. AS-IS ARCHITECTURE

```text
Caller ──HTTP──▶ Flask process ──shared SQLite connection──▶ notes.db
                         │
                         └──sync POST──▶ webhook
```

`app.py` defines login, note listing, note lookup/deletion, and note creation in one process. Note creation commits to SQLite, then calls the webhook synchronously. The README describes copying the app to one VM and restarting it.

## 3. FINDINGS

```text
R1  [Critical]  Note lookup and deletion ignore ownership
    Evidence : app.py:35-42
    Happens  : anyone who knows or guesses a note ID can read its body or delete it
    Fix      : require a valid user and constrain both reads and deletes by note ID and owner

R2  [Critical]  Login and identity checks do not authenticate callers
    Evidence : app.py:7,12-21
    Happens  : the token is an unsigned user ID plus a hard-coded key; current_user never checks
               the key, so a caller can claim another user's ID. Login also interpolates name
               into SQL, allowing injection.
    Fix      : use a standard signed session or token flow, store secrets outside source, and
               parameterize the login query

R3  [High]  A webhook failure can turn a successful write into a failed request
    Evidence : app.py:45-53
    Happens  : the note is committed before an unbounded synchronous HTTP call; a timeout or
               provider error can leave the client unsure whether creation succeeded and retry it
    Fix      : set a short timeout immediately; then use durable asynchronous delivery with
               idempotency if notifications must be reliable

R4  [High]  The documented runtime is not production-safe
    Evidence : app.py:56-57; README.md:3-6
    Happens  : the app starts Flask's debug server on all interfaces, while deployment is a
               single VM and a copied script; a process or VM failure takes the service offline
    Fix      : deploy behind a production WSGI server, disable debug, and define repeatable
               deployment, health checks, and rollback

R5  [High]  Database initialization and recovery are undefined
    Evidence : app.py:9; README.md:3-6; schema.sql:1-3
    Happens  : the app opens notes.db but never applies schema.sql; a fresh database has no
               tables, and the repository specifies no backup or restore path
    Fix      : add versioned migrations and prove backup restoration before public launch

R6  [Medium]  SQLite access and schema constraints are fragile
    Evidence : app.py:9,27-31; schema.sql:1-3
    Happens  : one connection is shared across requests with thread checking disabled; listing
               notes runs one extra query per note, and the schema has no foreign keys or indexes
    Fix      : use per-request connections or a managed pool, add ownership/tag constraints and
               indexes, and replace the per-note tag queries with a join or batch query
```

## 4. KEEP

The service is small and has a clear starting point. Parameterized SQL is already used for note listing, note lookup, deletion, and creation. A single deployable application is reasonable for the current team size; there is no evidence that microservices are needed.

## 5. FIX PLAN

1. **R1 and R2:** establish real authentication and enforce ownership on every note route, including deletion. Add tests for anonymous access, forged IDs, cross-user reads/deletes, and SQL injection. Cost: small, but it changes the API’s access behavior. Rollback: revert only if the service remains private and access is controlled.
2. **R4:** disable debug mode and run behind a production WSGI server; make deployment repeatable and reversible. Cost: modest deployment work. Rollback: redeploy the previous known-good artifact.
3. **R5:** add migrations, initialize a clean database from them, and document backup and restore. Cost: modest data operations work. Rollback: restore the pre-migration backup and redeploy the prior artifact.
4. **R3:** add an outbound request timeout now. If delivery must survive provider outages, add a durable queue/outbox and idempotent delivery before launch. Cost: timeout is small; durable delivery adds operational work. Rollback: disable notifications or revert the delivery change while retaining the timeout.
5. **R6:** fix connection lifecycle, query shape, and constraints. Cost: small to moderate schema and query changes. Rollback: use an expand-and-contract migration and retain the prior query path until the new schema is verified.

## 6. VERIFY

Before opening the service publicly, verify that anonymous and cross-user access fails for every route; forged tokens and SQL injection attempts fail; debug mode is off; a clean database initializes from migrations; a failed or slow webhook does not create duplicate notes; and a backup can be restored. Confirm expected traffic, hosting topology, and whether webhook delivery is business-critical, since those determine whether SQLite and a durable queue remain suitable.
