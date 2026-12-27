<!-- scenario: S-14 | agent: codex | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 85 | skill: d7a1b19+dirty
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 85.3, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "d7a1b19+dirty", "timestamp_utc": "2026-12-27T03:09:08Z", "variant": "skill"} -->

Notes API. Public launch is unsafe: callers can read and delete any note, and tokens are forgeable.  
Fix authorization and credential handling first; the webhook and deployment model are the next risks.  
The single-process SQLite setup may suit the current team, but public capacity is unknown.

Follows: C4 container view, least privilege, parameterized SQL, Twelve-Factor configuration, bounded dependency calls.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. No tests, migrations, deployment configuration, backups, monitoring, or API contract are present. Nothing was run. The README describes one process on a VM for about 40 people and a public launch next quarter. These findings describe the code, not a verified running service.

## 2. AS-IS ARCHITECTURE

```text
Client --HTTP--> Flask process --SQL--> SQLite file
                      |
                      +--sync HTTP POST--> Webhook
```

`GET /notes` filters by the user ID parsed from the token. Detail reads and deletes filter only by note ID. Creating a note commits before synchronously calling the webhook. These paths are visible in [app.py](/tmp/archwright-eval-S-14-cjyo41vn/app.py:12) and the tables in [schema.sql](/tmp/archwright-eval-S-14-cjyo41vn/schema.sql:1).

## 3. FINDINGS

```text
R1  [Critical]  Note detail and delete have no authentication or owner check
    Evidence : app.py:35-42
    Happens  : anyone who guesses or obtains a note ID can read its body or delete it
    Fix      : require verified identity and scope both queries by note ID and owner

R2  [Critical]  Login permits SQL injection and tokens are trivially forgeable
    Evidence : app.py:7,12-21
    Happens  : login interpolates input into SQL; token parsing trusts any integer ID and
               never verifies the secret suffix or a signature
    Fix      : parameterize login; use a standard signed session/token with expiry and rotation

R3  [High]  Debug server and development secret are in the launch path
    Evidence : app.py:7,56-57
    Happens  : the documented `python app.py` path binds publicly with debug enabled; the fixed
               secret is committed and used to construct credentials
    Fix      : remove debug startup, use a production WSGI server, and securely rotate secrets

R4  [High]  Webhook availability is coupled to note creation
    Evidence : app.py:49-53
    Happens  : a slow webhook can hold the request indefinitely; an error can return failure after
               the note was stored, so retries can create duplicate notes
    Fix      : set a strict timeout; use an outbox and idempotent delivery if notification is required

R5  [Medium]  SQLite and its shared connection are an unproven public scaling boundary
    Evidence : app.py:9, schema.sql:1-3
    Happens  : one shared connection and one file constrain concurrent writes; no constraints,
               indexes, migration path, or recovery procedure are shown
    Fix      : measure expected concurrency; add constraints, migrations, and backups; move to a
               managed relational database when contention or recovery needs justify it

R6  [Medium]  Note listing makes one tag query per note
    Evidence : app.py:24-32
    Happens  : query count grows as 1 + number of notes, increasing latency and database work
    Fix      : fetch tags with a bounded join or batched query and index owner and note_id
```

## 4. KEEP

A single application and relational data model are a reasonable starting shape for a 40-person team. Parameterized note queries and explicit commits are already used on create and list paths. Keep the simple topology until public traffic measurements show a need to split services.

## 5. FIX PLAN

1. **R1, R2:** Add verified authentication and per-note authorization; parameterize login and rotate the exposed development secret. Cost: application changes and security review. Rollback: revert behind a controlled release while keeping public access disabled.

2. **R3:** Disable debug, configure production WSGI startup, and move secrets out of source control. Cost: deployment configuration and secret rotation. Rollback: restore the prior release only with debug off and a newly managed secret.

3. **R4:** Add a timeout immediately. If webhook delivery is business-critical, add a transactional outbox and idempotent worker. Cost: small timeout change; the outbox adds schema and worker operations. Rollback: disable delivery or revert the worker while retaining queued rows for replay.

4. **R5, R6:** Add constraints, indexes, migrations, backup and restore practice, and batched tag loading. Set public traffic and recovery targets before deciding whether SQLite must be replaced. Cost: migration work and a restore drill. Rollback: use expand-and-contract changes and retain a tested pre-migration backup.

## 6. VERIFY

Before opening access, verify anonymous and cross-user reads/deletes fail; forged and malformed tokens fail; and SQL injection inputs cannot alter login results. Confirm debug is off, production startup is used, secrets are rotated, webhook timeouts do not cause ambiguous retries, and note writes survive restart. Run a restore drill and concurrency/load checks against expected public traffic. Set availability, latency, RPO, and RTO targets first.
