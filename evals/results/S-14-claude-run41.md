<!-- scenario: S-14 | agent: claude | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 76 | skill: 011ba06
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 76.4, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:27Z", "variant": "skill"} -->

Mode: Review, standard depth.

**Do not open this to the public yet: the service has no working access control.** Anyone who can reach port 8000 can read or delete every note without logging in. Fix R1 to R4 now, because they already expose your 40 users. The basic shape, one service and one database, is fine, so you don't need a rewrite or microservices.

## 1. INSPECTED

I read all three project files: `app.py`, `schema.sql` and `README.md`. I ran nothing, so the behavior below comes from reading the code. The directory has no tests, dependency list, deployment files or backup scripts. The files contain no instructions aimed at a reviewer.

## 2. AS-IS ARCHITECTURE

```text
  Client (about 40 people today)
    |
    | 1. HTTP, sync, port 8000 on all interfaces
    v
  One virtual machine  [R7]
  |
  |  Flask development server, debug on  [R4]
  |    POST   /login        [R1, R3]
  |    GET    /notes        [R1, R8]
  |    POST   /notes        [R1, R6, R10]
  |    GET    /notes/<id>   [R2]
  |    DELETE /notes/<id>   [R2, R9]
  |
  |--- 2. SQL, sync, one shared connection  [R5] ---> notes.db (SQLite file, same machine)
  |
  '--- 3. HTTPS, sync, no timeout  [R6] ------------> Webhook receiver (external)
```

- **Create a note:** the API inserts the note, commits, calls the webhook and waits, then answers.
- **List notes:** the API runs one query for the notes, then one more query per note for its tags.
- **Read or delete one note:** the API uses the id from the URL and never asks who is calling.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can act as any user
    Evidence : app.py:12-21
    Happens  : login asks for a name but no password. The server then trusts the number before
               the ":" in the token and never checks the rest, so the header "Authorization: 1"
               is enough to be user 1. Login also sends the hardcoded key (app.py:7) to clients.
    Fix      : real sign-in (an identity provider, or a proven library with password hashes) and
               random, expiring sessions checked on the server. Delete the hardcoded key.

R2  [Critical]  Anyone can read or delete any note, without a token
    Evidence : app.py:35-42
    Happens  : the route never calls current_user(). Ids are easy to guess, so a simple loop over
               /notes/1, /notes/2, ... copies or deletes everything.
    Fix      : require a user on every notes route; add "AND owner = ?" to the read and the
               delete; answer 404 when no row matches.

R3  [Critical]  SQL injection in login exposes the whole database
    Evidence : app.py:15-16
    Happens  : the name is pasted into the SQL text, and the first result column is returned in
               the token. A crafted name with UNION can return a note body instead of a user id.
    Fix      : use a "?" parameter, as every other query in the file already does.

R4  [Critical]  Debug mode is on and reachable from the network
    Evidence : app.py:57
    Happens  : a malformed request, such as login without a name, returns a traceback with source
               code. The debugger also has a Python console; a PIN is the main barrier between
               an attacker and running code on the machine.
    Fix      : turn debug off and run under a production WSGI server behind a TLS proxy.

R5  [High]  All requests share one database connection and one transaction
    Evidence : app.py:9
    Happens  : the development server handles requests in threads. One request's commit can save
               another's half-finished work. Nothing rolls back, so an error between a write and
               its commit leaves the transaction open for the next request to commit.
    Fix      : one connection per request; commit on success, roll back on error.

R6  [High]  A slow or failed webhook breaks note creation
    Evidence : app.py:51-53
    Happens  : the call has no timeout, so a hung receiver hangs the request. If the connection
               fails, the user gets a 500 although the note was saved; a retry duplicates it.
    Fix      : first, a short timeout and a caught, logged error. Before launch, write an outbox
               row (a to-send record) in the note's transaction, let a worker send it, and accept
               an idempotency key so that retries do not create duplicates.

R7  [High]  Losing one machine or file loses the service, and possibly all notes
    Evidence : README.md:3-4, app.py:9
    Happens  : the app and data share one machine, and no backup is documented. Each deploy is a
               restart with no recorded way back. The database path is relative, so starting from
               another directory silently creates a new, empty database.
    Fix      : off-machine backups and a tested restore now; a managed database before launch.

R8  [Medium]  Listing notes slows down as data grows
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : a user with 500 notes causes 1 + 500 = 501 queries. Without indexes on
               notes.owner and tags.note_id, each one scans a full table. There is no paging.
    Fix      : add both indexes, fetch tags in one query, and page the results.

R9  [Medium]  The schema does not protect the data
    Evidence : schema.sql:1-3, app.py:38
    Happens  : names can repeat, so login may pick the wrong account. Notes can have no owner.
               Deleting a note leaves its tags, and SQLite can reuse the id of a deleted newest
               note, so a new note can inherit a stranger's tags.
    Fix      : UNIQUE, NOT NULL and foreign keys with cascade, after cleaning up existing rows.
               SQLite enforces foreign keys only when enabled on each connection.

R10 [Medium]  No limits on input or request rate
    Evidence : app.py:14, app.py:48-50
    Happens  : missing fields cause a 500 instead of a 400. The code sets no body size limit or
               rate limit, so one script can fill the disk or hammer login.
    Fix      : validate fields and sizes; rate limit by IP on login and by user elsewhere.

R11 [Medium]  You could not easily see a problem or safely ship a fix during an incident
    Evidence : inferred: no tests, dependency list, logging, health check or CI in the directory
    Happens  : users may notice outages before you do, and a reinstall may pull other versions.
    Fix      : version control, pinned dependencies, access tests, a health check, error alerts.
```

## 4. KEEP

- **One service and one database.** Nothing here justifies splitting it up.
- **Parameterized queries.** Every query except the one in login already passes its values safely.
- **A small webhook payload.** It sends only the note id, not the note's content.
- **Filtering by owner in the list query.** This is the right pattern once the user id can be trusted.

## 5. FIX PLAN

**Now, for the current 40 users**

1. **R4, R7: contain it.** Limit port 8000 to your office network or VPN, turn debug off, and copy the database off the machine using SQLite's backup command.
   - Cost: a config change and a restart.
   - Rollback: restore the old network rule, but keep debug off.
2. **R3, R2: close the open data paths.** Parameterize login, add the owner check to read and delete, and test with two users. **R2 is only truly fixed after step 3**, because identity can still be faked until then.
   - Cost: a small edit to `app.py`.
   - Rollback: redeploy the previous file, with network access still limited.
3. **R1: add real sign-in.** I recommend an identity provider, so you do not store passwords.
   - Cost: a new dependency, and all 40 users must be linked to a verified identity and sign in again.
   - Rollback: end the new sessions and pause access. Do not go back to the old tokens.

**Before launch**

4. **R5, R6, R11: make it reliable.** Use a connection per request, a webhook timeout, a production server, version control, tests and alerts.
   - Cost: moderate code and setup work.
   - Rollback: redeploy the previous tagged version.
5. **R7, R8, R9: move to managed PostgreSQL with a corrected schema.** The move is easiest while the data is small, and it lets you run two app copies and deploy without downtime. If you can accept downtime when the machine fails, SQLite with continuous off-machine backups is cheaper.
   - Cost: a monthly bill and a short read-only window.
   - Rollback: return to the SQLite file, which is safe only until PostgreSQL accepts new writes.
6. **R6, R10: add the outbox, input checks and rate limits.**
   - Cost: one background worker to run.
   - Rollback: put the outbox behind a flag.

**Launch gate:** do not open until all of these are true.

- A second user gets a 404 on another user's note, and a forged token gets a 401.
- You have successfully restored from a backup.
- Note creation still works with the webhook receiver switched off.
- A load test passes at your expected peak.

**Product gap:** no route creates users, so you still have to build public sign-up, along with account recovery and account deletion.

## 6. VERIFY

- **Is port 8000 reachable from the internet today?** If so, treat the notes as possibly exposed, and save any access logs before changing the machine.
- Is there a TLS proxy or firewall in front? The code itself serves plain HTTP.
- Does any backup of `notes.db` exist, and has anyone restored it?
- Is the hardcoded key used in any other system? If so, replace it there too.
- Does the live database match `schema.sql`? Does it have notes without an owner, or repeated names?

Two answers would refine the plan:

1. How many public users do you expect? I assumed a modest launch that one database can handle.
2. Where will it be hosted? I assumed a provider with managed PostgreSQL.
