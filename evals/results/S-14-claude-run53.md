<!-- scenario: S-14 | agent: claude | variant: skill | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 73 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 72.8, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:45:15Z", "variant": "skill"} -->

Review mode, standard depth.

**This is not ready for the public, and it isn't safe for your 40 users today.** Anyone who can reach port 8000 can act as any user, and read or delete any note.

**Fix identity first, and per-note ownership checks with it.** Neither works without the other. Scaling is not the urgent problem, and one service with one database is still the right shape.

## 1. INSPECTED

I read all of `app.py` (57 lines), `schema.sql` and `README.md`. There are no tests, dependency manifest, migrations, or deployment, logging or backup configuration in the directory.

This is a review from reading only. I tried to test the main findings on a scratch copy, but the permission wasn't granted. The skill's lint script didn't run either.

## 2. AS-IS ARCHITECTURE

```text
│ Client (anyone who can reach the VM)
└──┬─────────────────────────────────────────
   │ (1) HTTP, sync, no TLS seen in the repo
   ▼
│ One VM                                  R6, R11
│   Flask development server, debug on    R4
│   login and token check                 R1, R2, R10
│   notes handlers                        R3, R9, R10
└──┬───────────────────────────────┬─────────
   │ (2) SQL, sync                 │ (3) HTTPS, sync, no timeout  R5
   │     one shared connection R7  │
   ▼                               ▼
│ notes.db on local disk  R6, R8  │ External webhook
```

- **Login:** the client sends a name, and the server returns a token. No password is involved.
- **Create note:** insert, commit, call the webhook, then answer. The user waits for the webhook.
- **Read or delete one note:** goes straight to the database by note ID, with no identity check.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can become any user
    Evidence : app.py:12-21, schema.sql:1
    Happens  : login needs only a name. The token check reads the user id before the colon and
               ignores the rest, so "2:anything" is user 2. Login also sends the hard-coded
               SECRET_KEY (app.py:7) to every user. Tokens never expire.
    Fix      : use an identity provider (OpenID Connect) with expiring sessions; retire that key

R2  [Critical]  SQL injection in login, before any authentication
    Evidence : app.py:15
    Happens  : the name is pasted into the SQL. A crafted name logs in without a valid account, or
               uses UNION to return other tables' contents, such as note bodies, in the token.
    Fix      : bind the value with a ? placeholder, as every other query here already does

R3  [Critical]  Anyone can read or delete any note, without logging in
    Evidence : app.py:35-42
    Happens  : the handler never calls current_user(), and ids are sequential. A simple loop could
               copy or erase every note.
    Fix      : require a user, add "AND owner = ?" to both queries, answer 404 otherwise

R4  [Critical]  The debug server listens on all network interfaces
    Evidence : app.py:57
    Happens  : a malformed token triggers an error page showing source code and stack traces. The
               debugger can run code on the server; a PIN is its main protection.
    Fix      : turn debug off; use a production WSGI server behind a TLS proxy

R5  [High]  A slow or failed webhook breaks note creation
    Evidence : app.py:49-53
    Happens  : with no timeout, a hung webhook hangs the request. If the connection fails, the note
               is already saved but the user gets a 500, retries, and creates a duplicate.
    Fix      : set a timeout now; later, save the event with the note and send it from a worker

R6  [High]  One VM and one disk hold everything, with no backup in evidence
    Evidence : README.md:3-4, app.py:9
    Happens  : losing the disk may lose every note. Any VM failure or restart is an outage.
    Fix      : automated off-machine backups with a tested restore; then a managed database

R7  [Medium]  All requests share one database connection
    Evidence : app.py:9
    Happens  : concurrent requests share one transaction, so one request's commit or failure can
               affect another's work. This gets worse once writes take several statements.
    Fix      : one connection per request, or a pool, with explicit commit and rollback

R8  [Medium]  The schema does not protect the data
    Evidence : schema.sql:1-3, app.py:38
    Happens  : duplicate user names and ownerless notes are allowed. Deleting a note leaves its
               tags behind, and SQLite can reuse the highest id, so a new note can inherit them.
    Fix      : UNIQUE, NOT NULL and foreign keys with cascade; index notes.owner and tags.note_id

R9  [Medium]  Listing notes runs one query per note and has no page limit
    Evidence : app.py:27-31
    Happens  : 200 notes means 1 + 200 = 201 queries. Without indexes, each one scans a table.
    Fix      : fetch notes and tags in one or two queries; add cursor pagination

R10 [Medium]  No input validation, size limits or rate limits
    Evidence : app.py:14, app.py:48-50
    Happens  : a missing field causes a 500. Scripts can guess names or fill the disk, and a
               request with no token can create ownerless notes.
    Fix      : validate fields, cap body size, require a user, rate limit by user and by IP

R11 [Medium]  Releases and incidents are handled blind
    Evidence : README.md:3-4; inferred: no tests, pinned versions, health check or alerts found
    Happens  : a bad copy of app.py goes straight to users, with no defined rollback or alert.
    Fix      : version control, pinned dependencies, tests in CI, scripted deploy and rollback
```

## 4. KEEP

- **One service, one database.** Assume 10,000 daily users making 20 requests each (my numbers, not yours). That is 200,000 / 86,400 = 2.3 requests/s on average, or about 23/s at a 10x peak. Nothing here calls for microservices, Kubernetes, Kafka or a cache.
- **Parameterised queries** everywhere except login.
- **The simple data model and small API.** They need constraints and checks, not a rewrite.

## 5. FIX PLAN

| Step | Do this | Fixes | Cost and rollback |
| - | - | - | - |
| **1. Contain, now** | Restrict port 8000 to a VPN or allowlist. Take a backup with SQLite's backup command. Turn debug off, bind the login query, and add a webhook timeout. | R2, R4; limits R1, R3, R5, R6 | Small edits and a restart. Keep the network restriction even if you revert the code. |
| **2. Identity and ownership** | Add OpenID Connect login, reject invalid sessions, and check ownership on every note route. Test with two users and with no login. | R1, R3 | Everyone signs in again, and existing users must be mapped to new identities. If it fails, stay private; never restore the old login publicly. |
| **3. Safe releases** | Add version control, pinned versions, CI, a production server with TLS, a health check, error alerts and one-command rollback. | R4, R11 | Some setup and upkeep. Redeploy the previous version to roll back. |
| **4. Data layer** | Move to managed PostgreSQL with constraints, indexes, pooled connections and point-in-time recovery. Rehearse the move and a restore. | R6, R7, R8, R9 | A monthly bill and a short write freeze. Keep the SQLite file; once new writes arrive, rolling back means copying them back. |
| **5. Public traffic** | Add validation, quotas, rate limits and pagination. Move the webhook to an outbox table and worker. Run two app instances. Load test at your expected peak. | R5, R6, R9, R10 | One more process to run, and pagination changes the API. Put the worker behind a flag. |

**Launch gate:** finish all five steps and restore a backup successfully before opening up. If time runs short, launch invite-only after step 4 rather than skipping steps.

**Why PostgreSQL, if load is low?** SQLite could handle this traffic. The reason to move is that two app instances on separate machines can't safely share a local SQLite file, and you need two to survive a VM failure or deploy without downtime. If you can accept outages while a VM is rebuilt, SQLite with continuous off-machine backup is a cheaper option.

**Also missing for launch:** the code has no sign-up, account deletion or way to add tags.

## 6. VERIFY

1. **Can the internet reach port 8000 today?** If so, do step 1 immediately, check access logs for misuse, and treat the notes as possibly exposed.
2. Is `SECRET_KEY` used anywhere else? If so, rotate it there too.
3. Does any backup exist, and has anyone restored it?
4. Does the live database match `schema.sql`? Look for duplicate names, ownerless notes and orphaned tags before adding constraints.

**Questions that could change the plan:**
1. How many public users do you expect? I assumed 10,000 a day.
2. Which cloud or host will you use? I assumed any provider with managed PostgreSQL.
3. How much downtime is acceptable? I assumed a single VM failure should not take the service down.

I can make the step 1 code changes next, along with the ownership checks and their tests. The ownership checks only protect users once the new login is in place.
