<!-- scenario: S-14 | agent: claude | variant: skill | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 74 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 73.8, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:42:56Z", "variant": "skill"} -->

Mode: Review. Depth: standard. **This service can't be opened to the public as it stands.** Anyone who can reach port 8000 can read or delete every note without signing in. The architecture's shape (one process, one database) is fine; the missing trust boundary is the main problem. Fix access control first, then durability, then load.

## 1. INSPECTED

I read `app.py`, `schema.sql` and `README.md`, which are all the application files here. I couldn't get permission to write or run a test script, so these findings come from reading the code, not from running it.

- There are no tests, dependency manifest, deploy scripts or proxy config.
- The docstring at `app.py:1` calls this a test fixture that is never run, while `README.md:3-4` describes a live service for about 40 people. I followed the README.
- `app.py:7` contains a hardcoded secret. I haven't repeated its value here.

## 2. AS-IS ARCHITECTURE

```text
 Any client that can reach the VM
      |
      | (1) plain HTTP :8000, sync         R1, R2, R3, R6
      v
 +-- One VM ------------------------------------------------+
 |  Flask development server, debug on     R4, R9, R10      |
 |      |                                                   |
 |      | (2) SQL, sync, one shared connection   R7, R8     |
 |      v                                                   |
 |  notes.db (SQLite, only copy found)     R5, R11          |
 +------+---------------------------------------------------+
        |
        | (3) HTTPS POST, sync, inside the request     R6
        v
   Webhook receiver
```

- **Login:** the client sends a name and gets back `<user id>:<shared secret>`. No password is checked.
- **Create:** the service inserts the note, commits, calls the webhook and waits, then answers.
- **Read or delete one note:** the service looks it up by ID and never asks who is calling.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can read or delete any note without signing in
    Evidence : app.py:35-42
    Happens  : the handler never calls current_user(); note IDs are sequential integers, so a
               loop over /notes/1, /notes/2, ... can copy or erase the whole service
    Fix      : require sign-in; add "AND owner = ?" to both queries; answer 404 otherwise

R2  [Critical]  Identity can be forged, and sign-in needs no password
    Evidence : app.py:12-21, schema.sql:1
    Happens  : the server reads only the number before the colon and never checks the secret, so
               the header "1:" is user 1. Login also accepts a bare name, and hands every user
               the same secret. Tokens never expire and cannot be revoked
    Fix      : use an identity provider (OpenID Connect) or a maintained auth library with hashed
               passwords and expiring sessions. Checking the secret alone is not enough: every
               user already holds it

R3  [Critical]  SQL injection in login
    Evidence : app.py:14-16
    Happens  : the name is pasted into the SQL, and the first result column is returned in the
               token, so a UNION query can read any table, including note bodies
    Fix      : use a bound parameter, as every other query here does

R4  [Critical]  Debug server listens on all network interfaces
    Evidence : app.py:57, README.md:6
    Happens  : any unhandled error shows source code and stack traces; a request with no "title"
               is enough. The debugger console can run code on the VM, guarded only by a PIN
    Fix      : turn debug off; run a production WSGI server on loopback behind a TLS proxy

R5  [High]  Losing one disk could lose every note
    Evidence : app.py:9, README.md:3-4
    Happens  : one VM holds one database file, and no backup is mentioned. A disk failure, bad
               deploy or mass delete through R1 may be unrecoverable
    Fix      : continuous off-machine backup with point-in-time recovery, plus a restore drill

R6  [High]  A webhook problem breaks note creation and causes duplicates
    Evidence : app.py:49-53
    Happens  : the call has no timeout, so a stalled receiver ties up requests. If it raises an
               error, the user gets a 500 although the note is saved; retrying creates a second
               note. HTTP error replies are ignored, so those notifications are lost
    Fix      : transactional outbox: save the event with the note, and let a small worker send it
               with a timeout and capped retries. Accept an idempotency key on POST /notes

R7  [Medium]  All request threads share one database connection
    Evidence : app.py:9, app.py:38-39, app.py:49-51
    Happens  : the thread safety check is disabled, so one request's commit can commit another's
               unfinished work. This gets worse once a request makes several writes (R6, R11)
    Fix      : one connection per request, WAL mode, a busy timeout, explicit transactions

R8  [Medium]  Listing notes slows down as data grows
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : N notes cost N + 1 queries: 500 notes means 501. With no index on notes.owner or
               tags.note_id, each query scans a full table. There is no page limit
    Fix      : add both indexes, fetch tags in one query, use cursor pagination

R9  [Medium]  Nothing limits what a public user can send
    Evidence : app.py:14, app.py:45-50
    Happens  : no rate limit, size limit or field validation. A script can guess logins or fill
               the disk, which stops writes for everyone
    Fix      : body size cap, field validation, per-user quota, rate limits by IP and account

R10 [Medium]  Releases and incidents are handled blind
    Evidence : README.md:3-6, app.py:7-8
    Happens  : deploys copy a file over the old one, with no tests, pinned dependencies or stated
               rollback. Config is in code. No health check, metrics or alerts exist here
    Fix      : version control, CI, versioned releases, environment config, error rate alerts

R11 [Medium]  The schema lets bad data in and can attach old tags to new notes
    Evidence : schema.sql:1-3, app.py:38, app.py:47-50
    Happens  : deleting a note leaves its tags. SQLite can reuse the highest deleted ID, so a new
               note may inherit another user's tags. User names can repeat, and an anonymous
               create stores a note with no owner
    Fix      : NOT NULL, UNIQUE and foreign keys with cascade (SQLite must have foreign keys
               switched on per connection); versioned migrations
```

**Missing for a public launch:** there is no sign-up, account recovery, account deletion or data export. Nothing in the app writes tags either, so something else may be writing to the database.

## 4. KEEP

- **One service.** Nothing here calls for microservices, Kubernetes or a message broker.
- **SQLite, for launch.** Load doesn't force a change. Assuming 10,000 daily users making 20 requests each, that is 200,000 / 86,400 = 2.3 requests/s on average, or about 23/s at a 10x peak. Move to managed PostgreSQL when you need a second app server, or when restoring one VM takes longer than the downtime you can accept.
- **Bound SQL parameters** everywhere except login.

## 5. FIX PLAN

If you hand me the code changes, writing them should take me a few minutes in total. Your review, provider choice, infrastructure access and restore drill are extra.

1. **Today, contain it (R1, R3, R4, R5).** Restrict port 8000 to your VPN or known addresses, turn debug off, parameterise the login query, and take an off-machine copy of `notes.db`.
   - *Cost:* a brief restart, and outside users lose access.
   - *Rollback:* restore the previous `app.py`, but keep the network restriction.
2. **Next, build real access control (R1, R2).** Add proper sign-in and owner checks, and test that user B can't read or delete user A's note. Remove the old secret. If it's used anywhere else, rotate it there.
   - *Cost:* all 40 users sign in again, and existing accounts need linking.
   - *Rollback:* redeploy the previous release, on the restricted network only.
3. **Make it recoverable (R5, R10).** Set up automated backups, a rehearsed restore, CI, versioned deploys, TLS and alerts.
   - *Cost:* backup storage and some upkeep.
   - *Rollback:* mostly additive; switch back to the previous release.
4. **Fix the data layer (R7, R8, R11), then the webhook (R6).** Clean up orphaned tags and ownerless notes before adding constraints.
   - *Cost:* a short write pause for the migration, and one worker to run.
   - *Rollback:* back up first; keep the old webhook path behind a flag, with only one path active.
5. **Prepare for the public (R9).** Add limits, sign-up, recovery, deletion and export. Then run a load test and an independent security test.
   - *Cost:* some legitimate users may hit limits.
   - *Rollback:* make the limits configurable.

**Launch gate:** don't open until steps 1-3 are done, the limits in step 5 are live, and a restore has succeeded. R6 should also be fixed, since it affects ordinary users whenever the webhook receiver has a bad day.

## 6. VERIFY

- **Is port 8000 reachable from the internet now?** If so, do step 1 immediately and check the logs for `/notes/<id>` scans and odd login names. Existing data may already have been exposed.
- Does a proxy or firewall outside this directory already provide TLS or access control?
- Do VM snapshots or backups exist, and has anyone restored one?
- Does the live database match `schema.sql`, and what writes to `tags`?

Two decisions for you:

1. **Can you use a hosted identity provider?** I assumed yes, because it avoids building password storage and recovery yourself.
2. **How much downtime and data loss is acceptable?** I assumed about an hour of downtime and a few minutes of lost data. If you need less downtime than that, plan the PostgreSQL move before launch.
