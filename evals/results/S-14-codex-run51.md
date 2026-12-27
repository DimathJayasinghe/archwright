<!-- scenario: S-14 | agent: codex | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 50 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 49.9, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:40:11Z", "variant": "skill"} -->

Review, standard depth. The current code is unsafe to expose publicly: anonymous callers can read or delete notes, and login can be manipulated.
Keep the single service shape for now; fix identity and ownership checks before choosing larger infrastructure.
The repository has no deployment, backup, or operational configuration, so launch readiness cannot be established from these files.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. No deployment, dependency, migration, backup, test, or CI files are present. I did not run the service. The README says the current plan is one process and one SQLite file for a team of about 40, with public access planned next quarter.

## 2. AS-IS ARCHITECTURE

```text
Internet
   │ HTTP request
   ▼
Flask app (one process)
   ├── SQLite file (notes.db)
   └── synchronous HTTP request ──▶ webhook
```

Observed flows:

- Login reads a user by name and returns a token made from the database ID and a source-code secret.
- Note listing filters by the ID parsed from the `Authorization` header, then queries tags once per note.
- Note detail and deletion use only the note ID; they do not check who is calling.
- Note creation trusts the parsed header ID, writes to SQLite, then waits for the webhook request to finish.

## 3. FINDINGS

```text
R1  [Critical]  Note detail and delete have no authentication or ownership check
    Evidence : app.py:35-42
    Happens  : anyone who knows or guesses a note ID can read its body or delete it
    Fix      : require authenticated identity and include owner in both read and delete queries

R2  [Critical]  The token is not authenticated
    Evidence : app.py:7, app.py:19-21
    Happens  : a caller can send any user ID in Authorization; current_user never checks a
               signature, expiry, or even the secret
    Fix      : use a maintained session or token implementation; reject missing and invalid
               credentials on every protected route

R3  [Critical]  Login builds SQL from untrusted input
    Evidence : app.py:14-16
    Happens  : a crafted name can change the SQL query and may bypass login or expose data
    Fix      : parameterize the query and validate the request body

R4  [High]  Debug mode is enabled on a public bind address
    Evidence : app.py:56-57
    Happens  : running this entry point publicly exposes a development server and debug
               behavior to untrusted traffic
    Fix      : disable debug mode and serve through a production WSGI server behind TLS

R5  [High]  Note creation can stall or fail because of the webhook
    Evidence : app.py:49-53
    Happens  : the webhook call has no timeout and is in the request path after the note is
               committed; a slow or failed webhook delays or errors the response
    Fix      : set a short timeout and move delivery to a durable outbox/worker if delivery
               must be reliable

R6  [Medium]  SQLite access is shared through one global connection
    Evidence : app.py:9
    Happens  : concurrent requests share one connection with cross-thread checks disabled;
               behavior and write contention become operational risks as traffic grows
    Fix      : use per-request connections and explicit transactions; measure write load
               before deciding whether SQLite still fits

R7  [Medium]  Listing notes issues one tag query per note
    Evidence : app.py:27-31
    Happens  : query count grows with the number of notes returned, increasing latency
    Fix      : fetch tags in one joined or batched query, and paginate the notes response

R8  [Medium]  Schema does not enforce ownership or referential integrity
    Evidence : schema.sql:1-3
    Happens  : notes can lack valid owners and tags can refer to missing notes; there are
               no indexes declared for the access paths
    Fix      : add foreign keys, NOT NULL constraints, and indexes through versioned migrations
```

## 4. KEEP

A single Flask service is a reasonable starting shape for the documented team size. Parameterized SQL is already used for note listing, note creation, and note ID lookups. There is no evidence here that microservices or a database migration should be the first move.

## 5. FIX PLAN

1. **R1–R3: Establish real identity and authorization.** Replace the token scheme, require authentication on protected routes, scope every note read/delete to its owner, and parameterize login. Cost: small to medium code change, depending on the chosen identity flow. Rollback: revert the application change; keep public exposure disabled until the fix is restored.
2. **R4: Make the serving configuration production-safe.** Disable debug mode and run behind a production WSGI server with TLS termination. Cost: deployment work; exact effort depends on the VM setup, which is not included. Rollback: restore the previous deployment configuration while keeping the service private.
3. **R5: Bound webhook impact.** Add a timeout immediately. If webhook delivery must survive outages, add an outbox and a worker with bounded retries and idempotency. Cost: timeout is small; durable delivery adds a component and operating work. Rollback: return to synchronous delivery only with a timeout.
4. **R6–R8: Harden persistence and query behavior.** Add migrations, constraints, indexes, per-request connections, and batched tag retrieval. Cost: schema and deployment changes; test migration and restore paths before release. Rollback: use an expand-and-contract migration and keep the prior schema usable during rollout.

## 6. VERIFY

Before opening the service, verify:

- Anonymous requests and forged IDs cannot read, create, or delete notes.
- A user cannot access another user’s notes, including through detail and delete routes.
- Login input is parameterized and malformed or missing JSON returns a controlled client error.
- Debug mode is off in the deployed process, and TLS is enforced at the public boundary.
- Webhook timeouts and failure behavior are bounded; confirm whether delivery needs durable retries.
- Concurrent requests, database backup and restore, schema migration, and rollback work in the actual VM deployment.
- Rate limits, request-size limits, logging, monitoring, and an incident path exist; none are shown in this repository.
