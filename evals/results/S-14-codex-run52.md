<!-- scenario: S-14 | agent: codex | variant: skill | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 50 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 49.7, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:42:32Z", "variant": "skill"} -->

Review mode — the architecture is small, but its public trust boundary is broken. Fix authentication and per-note authorization before exposing it; the current endpoints let callers read or delete notes without proving ownership.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. No code was run. There are no dependency, test, deployment, or operations files in this directory, so runtime and backup behavior could not be checked.

## 2. AS-IS ARCHITECTURE

```text
Caller ──HTTP──▶ Flask process ──shared SQLite connection──▶ notes.db
                         │
                         └──sync HTTP──▶ webhook
```

`POST /login` queries users and issues a token. Notes requests query or write SQLite; note creation then calls the webhook synchronously. The diagram and flows are observed in `app.py:12-53`. The README describes one process and one SQLite file copied to a VM (`README.md:3-4`).

## 3. FINDINGS

```text
R1  [Critical]  Authentication tokens can be forged
    Evidence : app.py:7,19-21
    Happens  : the token carries a user id and a hardcoded secret, but current_user
               accepts only the id and never verifies the secret or token signature
    Fix      : use a standard signed session or token implementation, keep its key
               in deployment secrets, and reject missing or invalid credentials

R2  [Critical]  Note reads and deletes have no ownership check
    Evidence : app.py:35-42
    Happens  : anyone who knows or guesses a note id can read or delete it; neither
               route checks the caller or filters by note owner
    Fix      : require an authenticated user and query/delete by both note id and
               owner id; return 404 when that owned note does not exist

R3  [High]  Login interpolates untrusted input into SQL
    Evidence : app.py:14-16
    Happens  : a crafted name changes the SQL query and can select a user row,
               undermining authentication even if token validation is repaired
    Fix      : use a parameterized query and validate request JSON and field types

R4  [High]  Debug server is exposed on every interface
    Evidence : app.py:56-57
    Happens  : running the documented command binds a debug Flask server to
               0.0.0.0, exposing development behavior on the network
    Fix      : run behind a production WSGI server and keep debug mode disabled

R5  [High]  One global SQLite connection is shared across request threads
    Evidence : app.py:9
    Happens  : concurrent requests share connection and transaction state; the
               single-process setup also makes scaling to multiple app instances
               dependent on a shared local file
    Fix      : use a connection per request and explicit transaction handling;
               measure write contention, then move to a server database before
               adding multiple app instances

R6  [Medium]  Webhook delivery is part of the create-note request
    Evidence : app.py:49-53
    Happens  : a slow or unavailable webhook delays or fails the response after
               the note is already committed; there is no timeout or retry policy
    Fix      : set a short timeout immediately; if reliable delivery is required,
               add an outbox and worker with bounded retries and idempotency

R7  [Medium]  List endpoint makes one tags query per note
    Evidence : app.py:27-31
    Happens  : query count grows with the number of notes, increasing database
               work and response latency
    Fix      : fetch tags in one joined or batched query and paginate the notes

R8  [Medium]  Schema does not enforce ownership or relationships
    Evidence : schema.sql:1-3
    Happens  : notes can refer to missing users, tags can refer to missing notes,
               and the schema has no uniqueness or lookup indexes
    Fix      : add foreign keys, required fields, indexes, and versioned migrations
```

## 4. KEEP

A single Flask application and relational store are reasonable for a team of about 40. The parameterized note insert and owner-filtered list query are good foundations (`app.py:27`, `app.py:49-50`). There is no evidence here that microservices or a rewrite would solve the launch blockers.

## 5. FIX PLAN

1. **R1–R3:** Replace token parsing with verified authentication, parameterize login, validate inputs, and enforce ownership on every note operation. Cost: focused application changes. Rollback: revert the release; do not reopen access with the current auth behavior.
2. **R4:** Deploy through a production WSGI server with debug disabled. Cost: deployment configuration and process supervision. Rollback: restore the prior deployment configuration while keeping debug off.
3. **R5, R8:** Add request-scoped database connections, transaction handling, schema constraints, indexes, and migrations. Test the migration on a copy of the data and keep a restore path before rollout.
4. **R6–R7:** Add webhook timeouts first; batch and paginate note listing. Add an outbox only if webhook delivery must survive outages. Cost: moderate code and operational work; roll back each change independently.
5. Before public launch, establish backups and a tested restore procedure, plus basic monitoring and rate limits for login and write endpoints. These controls are not visible in the inspected files.

## 6. VERIFY

Check the deployed ingress and server configuration, who can create accounts, current traffic and data size, whether the SQLite file is backed up and restorable, and whether webhook delivery is required to be reliable. After fixes, verify anonymous and cross-user read/delete attempts fail, invalid tokens are rejected, and concurrent requests do not corrupt or block database work.
