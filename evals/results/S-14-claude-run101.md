<!-- scenario: S-14 | agent: claude | variant: skill | run: 101
     date: 2026-12-27 | exit: 0 | seconds: 109 | skill: 7b5437f
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 101, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 108.6, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "7b5437f", "timestamp_utc": "2026-12-27T11:05:01Z", "variant": "skill"} -->

Mode: Review, standard depth.

**Do not open this to the public yet: it has no working access control.** Anyone who can reach the port can act as any user, and can read or delete any note without logging in.
The overall shape (one process, one database) is fine. Fix identity and ownership first, then backups and the blocking webhook, then the slow queries. You do not need microservices or a rewrite.

## 1. INSPECTED

I read all of `app.py`, `schema.sql` and `README.md`. These findings come from reading the code; I did not run the service. There are no tests, dependency list, deployment files or backup scripts in the directory. The docstring at `app.py:1` calls this a test fixture that is never run, while `README.md:3-4` describes a live service for about 40 people. I reviewed it as the live service.

## 2. AS-IS ARCHITECTURE

```text
┌──────────┐  1. HTTP, sync   ┌──────────────────┐  2. SQL, sync   ┌─────────────┐
│ Client   │─────────────────▶│ Flask dev server │────────────────▶│ notes.db    │
│          │                  │ R1 R2 R3 R4      │                 │ R5 R8 R10   │
└──────────┘                  │ R7 R9 R11        │                 └─────────────┘
                              └──────────────────┘
                                       │  3. HTTPS, sync, no timeout
                                       ▼
                              ┌──────────────────┐
                              │ Webhook receiver │
                              │ R6               │
                              └──────────────────┘
The server and notes.db share one virtual machine.
```

- **Create a note:** read the user id from the header, insert, commit, call the webhook, answer.
- **List notes:** one query for the notes, then one more query per note for its tags.
- **Read or delete one note:** goes straight to the database by note id, with no identity check.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can act as any user
    Evidence : app.py:12-21
    Happens  : sending "Authorization: 1" makes the caller user 1, because the server reads the id
               and never checks the rest of the token. Login asks only for a name, no password.
               It also returns the hardcoded secret (app.py:7) to everyone who logs in.
    Fix      : use an identity provider (OpenID Connect) with expiring, verified sessions. Remove
               the secret from the code and never reuse its value.

R2  [Critical]  Anyone can read or delete any note without logging in
    Evidence : app.py:35-42
    Happens  : this route never calls current_user(). Ids are sequential, so a short loop over
               /notes/1, /notes/2, ... can copy or erase every note.
    Fix      : require login, add "AND owner = ?" to both queries, answer 404 if nothing matches.

R3  [Critical]  SQL injection in login exposes the database
    Evidence : app.py:14-16
    Happens  : the name is pasted into the SQL. A crafted name with a UNION can select any value,
               such as a private note body, and the reply returns it inside the token.
    Fix      : use a "?" parameter, as every other query in the file already does.

R4  [Critical]  Debug server listens on every network interface
    Evidence : app.py:57
    Happens  : any unhandled error returns a debug page that exposes source code. Its console can
               run code on the machine and is protected only by a PIN. Traffic is plain HTTP.
    Fix      : turn debug off, run under a production server such as gunicorn, bind it to
               localhost, and put a reverse proxy with TLS in front.

R5  [High]  Losing one machine or one file can lose every note
    Evidence : app.py:9, README.md:3-4
    Happens  : all data is in one file on one machine, and no backup is described. A failed disk
               or a bad delete is then permanent.
    Fix      : replicate continuously to storage in another account, and rehearse a restore.

R6  [High]  A slow or failing webhook breaks note creation
    Evidence : app.py:51-53
    Happens  : the call has no timeout, so a hung receiver holds the request open. If the call
               fails, the user gets a 500 although the note was saved; a retry creates a duplicate.
    Fix      : save an "outbox" row in the same transaction as the note, and let a small worker
               send it with a timeout and limited retries. Accept an idempotency key on create.

R7  [Medium]  All requests share one database connection
    Evidence : app.py:9
    Happens  : threads share one transaction, so one request can commit another's unfinished work.
               Nothing rolls back after an error. Today's single-statement writes limit the harm;
               the first multi-step write, such as the R6 outbox, makes it serious.
    Fix      : one connection per request, rollback on error, WAL mode and a busy timeout.

R8  [Medium]  Listing notes gets slower as total data grows
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : 200 notes means 1 + 200 = 201 queries. With no index on tags.note_id, each tag query
               scans the whole table: at 1,000,000 tags, 200 x 1,000,000 = 200 million rows read
               for one page. There is no page limit either.
    Fix      : index notes(owner, id) and tags(note_id), fetch tags in one query, add pagination.

R9  [Medium]  No limits on input or request rate
    Evidence : app.py:14, app.py:21, app.py:48-50
    Happens  : a script can fill the disk with huge or endless notes. No login is needed: a missing
               header stores a note with no owner. A malformed header or missing field gives a 500.
    Fix      : reject missing identity with 401, validate fields and sizes, cap the request body,
               and add rate limits per user and per IP address.

R10 [Medium]  The schema allows broken data, and tags can reach the wrong note
    Evidence : schema.sql:1-3, app.py:38
    Happens  : deleting a note leaves its tags. SQLite can reuse the id of a deleted newest note,
               so the next note, perhaps another user's, inherits them. User names can also repeat.
    Fix      : clean up bad rows, then add NOT NULL, UNIQUE and foreign keys with cascading delete.
               SQLite enforces foreign keys only when enabled on each connection.

R11 [Medium]  No safe way to release, or to notice an outage
    Evidence : README.md:3-6
    Happens  : releases are a file copy and restart, with no described test or rollback. No health
               check, logging or alerting appears in the code, so users would report outages first.
    Fix      : version control, pinned dependencies, automated tests, a scripted release that keeps
               the previous version, a health endpoint, and alerts on errors and latency.
```

## 4. KEEP

- **One application.** Nothing here justifies microservices, Kubernetes or a message broker.
- **SQLite, for now.** Suppose 10,000 daily users make 50 requests each: 500,000 / 86,400 = 5.8 requests per second, or about 58 at a 10x peak. That is a modest load once R7 and R8 are fixed. The user count is my assumption, so load-test with your own forecast.
- **Parameterised queries** everywhere except login.

Move to managed PostgreSQL when you need a second app server, or cannot accept downtime while one machine is restored. If the public launch already promises that, move before launch, while the data is small.

## 5. FIX PLAN

1. **Now, contain it (R3, R4, R5).** Restrict the port to your VPN or office network, turn debug off, parameterise the login query, and take a first backup.
   Cost: a restart, and remote users need the VPN. Rollback: restore the old file, but keep the network restriction and debug off.
2. **Real identity and ownership (R1, R2).** Ship these together: ownership checks mean nothing while identity can be forged. Add tests where user B tries to read and delete user A's note.
   Cost: an identity provider to run or pay for, everyone signs in again, and existing names must be mapped to verified accounts. Rollback: return to the old version only behind the VPN.
3. **Protect the data (R5, R7, R10).** Automate backups, rehearse a restore, then fix connections and constraints.
   Cost: backup storage and a short maintenance window. Rollback: restore the copy taken just before.
4. **Make releases repeatable (R11).** Do this before the larger changes below.
   Cost: pipeline upkeep. Rollback: the manual copy still works.
5. **Decouple the webhook (R6).** Cost: one worker to monitor, and receivers must tolerate duplicates. Rollback: a flag restores the direct call, with a timeout.
6. **Prepare for public traffic (R8, R9).** Then load-test at your forecast peak.
   Cost: pagination changes the list API for existing clients. Rollback: drop the indexes, raise the limits.

**Launch gate:** steps 1 to 6 done, the two-user tests pass, a restore has been rehearsed, and someone outside the team has tested the security. Public signup, account deletion and abuse reporting do not exist yet, so plan them as launch features too.

## 6. VERIFY

- **Is port 8000 reachable from the internet today?** If so, do step 1 immediately and check access logs for unfamiliar reads and deletes.
- Is the hardcoded secret used by any other system? If so, rotate it there.
- Does a proxy already provide TLS, and does the machine have snapshots? Neither is in the repository.
- What writes tags? No route in `app.py` does, so another program may be using the database.
- Who receives the webhook, and does it need every event?
- How many public users do you expect, and how much downtime is acceptable? I assumed 10,000 daily users and that restoring one machine is tolerable. This decides SQLite or PostgreSQL.
