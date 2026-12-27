<!-- scenario: S-14 | agent: codex | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 57 | skill: 756f847
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 57.0, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:30:16Z", "variant": "skill"} -->

**Mode: Review.** The app is a prototype and is not safe to expose publicly: unauthenticated callers can read or delete notes, and the token check lets callers impersonate users. Fix access control and remove debug mode before launch work; then address the single-process database and blocking webhook.

## 1. INSPECTED

Read `app.py`, `schema.sql`, and `README.md`. There are no dependency, deployment, migration, backup, CI, or operations files in the repository, so those controls could not be reviewed. Nothing was run.

There is a launch-readiness mismatch: `app.py:1` calls this a fixture that is never run, while `README.md:3-6` describes running it on one VM and opening it publicly next quarter.

## 2. AS-IS ARCHITECTURE

```text
Client
  │ HTTP, sync
  ▼
Flask app in one process
  ├── SQLite connection ── notes.db
  └── POST /notes ── sync HTTP ── webhook
```

`POST /notes` writes to SQLite and then waits for the webhook before responding (`app.py:45-53`). `GET /notes` reads notes and fetches tags once per note (`app.py:24-32`). Single-note reads and deletes query by note ID alone (`app.py:35-42`).

## 3. FINDINGS

```text
R1  [Critical]  Note reads and deletes do not check ownership or authentication
    Evidence : app.py:35-42
    Happens  : anyone who knows or guesses a note ID can read its body or delete it
    Fix      : require valid authentication and scope both queries by note ID and owner

R2  [Critical]  Callers can forge the token and impersonate any user
    Evidence : app.py:19-21; app.py:12-16
    Happens  : current_user trusts the token's first number and never checks its secret;
               login issues a token after matching a name, with no password check
    Fix      : use a standard authentication flow and verify signed credentials server side

R3  [Critical]  Login builds SQL from untrusted input
    Evidence : app.py:12-16
    Happens  : a crafted name changes the SQL query and can bypass the intended lookup
    Fix      : use a parameterized query and validate the login request

R4  [High]  Debug mode is enabled on the public bind address
    Evidence : app.py:56-57
    Happens  : the development server and debugger are exposed when run as documented
    Fix      : disable debug mode and serve through a production WSGI server

R5  [High]  A webhook outage can stall note creation and produce duplicate retries
    Evidence : app.py:49-53
    Happens  : the request has no timeout; the note is committed before the webhook call,
               so a failed response can leave a saved note while the client sees an error
    Fix      : set a short timeout and move delivery to durable background work with
               idempotent handling

R6  [High]  One VM and one SQLite file are the whole service and data path
    Evidence : README.md:3-4; app.py:9
    Happens  : a VM or file failure takes the service down; there is no documented backup
               or restore path, and this deployment does not provide shared multi-instance storage
    Fix      : define recovery targets, automate and test backups, then choose a
               production database and deployment model for the expected public load

R7  [Medium]  Listing notes performs an N+1 query pattern
    Evidence : app.py:24-32
    Happens  : each note triggers another tags query, so database round trips grow with
               the number of notes returned
    Fix      : fetch tags in a bounded query or join, and paginate the notes list

R8  [Medium]  The schema does not enforce basic relationships or lookup indexes
    Evidence : schema.sql:1-3
    Happens  : notes can reference missing owners, tags can reference missing notes,
               and the owner and tag lookups have no declared indexes
    Fix      : add foreign keys, appropriate indexes, and migrations after checking existing data
```

## 4. KEEP

A single app and database are a reasonable starting shape for a small team service. The SQL in the note-list and note-create paths is parameterized, and the code is small enough to secure without a rewrite.

## 5. FIX PLAN

1. **R1-R3:** Replace the login/token scheme, enforce authentication and per-note ownership on every
   route, and parameterize the login query. Cost: moderate; changes the auth contract. Rollback:
   deploy behind a restricted access boundary and retain the old version only while access remains
   private.
2. **R4:** Turn off debug mode and run behind a production WSGI server. Cost: low. Rollback: revert
   the deployment config while keeping the service private.
3. **R5:** Add a bounded webhook timeout first, then move delivery to durable background work with
   deduplication. Cost: moderate; introduces delivery state and operational work. Rollback: disable
   webhook delivery behind a flag while keeping note writes available.
4. **R6:** Set recovery objectives, add automated backups, and perform a restore drill. Choose the
   database and deployment topology only after estimating public traffic and data growth. Cost:
   moderate to high, depending on target. Rollback: keep the existing app available until the new
   data path is verified; preserve a tested restore point.
5. **R7-R8:** Paginate and batch tag reads; add indexes and relational constraints through
   migrations. Cost: low to moderate. Rollback: use expand-and-contract migrations and retain
   compatibility with the prior schema during rollout.

## 6. VERIFY

Before public launch, verify with two separate users that cross-user reads and deletes fail, forged
tokens fail, and login input cannot alter the query. Confirm debug mode is off in the deployed
process. Exercise webhook timeout and retry behavior, measure list-query counts at realistic note
volumes, and complete a database restore drill. Also resolve whether this code is intended to be
the runnable service, since the source and README disagree.
