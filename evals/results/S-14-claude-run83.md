<!-- scenario: S-14 | agent: claude | variant: skill | run: 83
     date: 2026-12-27 | exit: 0 | seconds: 80 | skill: 756f847
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 83, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 79.6, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:33:55Z", "variant": "skill"} -->

Review of the notes API, standard depth, from reading the code only. I tried to reproduce the bugs in a scratch copy, but the permissions here blocked it. The review skill's lint script was blocked too.

**It isn't ready for the public. The main problem is that nothing checks who is calling: anyone who can reach port 8000 can read or delete every note.** Turn off debug mode and restrict network access today, then fix identity and ownership. One process and one database is a sound design, so you don't need a rewrite or microservices.

## 1. INSPECTED

I read all of `app.py`, `schema.sql` and `README.md`. There are no tests, dependency manifest, deployment files or backup configuration in the directory.

`app.py:1` calls the file a test fixture that is never run, while `README.md:3-6` describes a live service for about 40 people. I assumed the README is right.

## 2. AS-IS ARCHITECTURE

```text
  Any client that can reach port 8000
    │
    │ (1) HTTP, sync; Authorization header is not verified [R1]
    ▼
  ┃ Flask development server, debug on [R4], one VM [R5]
  ┃   POST   /login        SQL injection [R3]
  ┃   GET    /notes        one query per note [R9]
  ┃   POST   /notes        waits for the webhook [R6]
  ┃   GET    /notes/<id>   no owner check [R2]
  ┃   DELETE /notes/<id>   no owner check [R2], leaves tags [R8]
    │                                   │
    │ (2) SQL, sync                     │ (3) HTTPS, sync, no timeout [R6]
    │     one shared connection [R7]    │
    ▼                                   ▼
  ┃ notes.db (SQLite file) [R5]       ┃ External webhook
```

- **Create note:** insert, commit, call the webhook, then answer. A webhook failure therefore comes after the note is saved.
- **List notes:** one query for the notes, then one more per note for its tags.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can act as any user
    Evidence : app.py:12-21, app.py:7
    Happens  : login asks for a name and no password. The server then reads only the user id from
               the token and never checks the rest, so "1:anything" is user 1. Every token also
               contains the server's hardcoded secret.
    Fix      : use an identity provider or a proven login library, with expiring sessions; make
               login names unique; move the secret out of the code and replace it

R2  [Critical]  Anyone can read or delete any note by its number
    Evidence : app.py:35-42
    Happens  : this route never calls current_user(). Counting up from /notes/1 reads every note,
               and DELETE removes them. No token is needed.
    Fix      : require a user; add "AND owner = ?" to both queries; answer 404 if no row matches

R3  [Critical]  SQL injection in login exposes the whole database
    Evidence : app.py:15-16
    Happens  : the name is pasted into the SQL. A crafted name can select any value, such as a
               note body, and the server returns it inside the token.
    Fix      : use a "?" parameter, as the other queries already do

R4  [Critical]  The debug server is exposed on all network interfaces
    Evidence : app.py:57
    Happens  : an error, such as a malformed token at app.py:21, shows source code to the caller.
               The debugger can also run code on the server, protected mainly by a PIN.
    Fix      : debug off; run under a production server such as gunicorn, behind a TLS proxy

R5  [High]  Losing one disk could lose every note
    Evidence : README.md:3-4, app.py:9; inferred: no backup is mentioned anywhere
    Happens  : the VM, its disk and the file are each a single copy. The relative path also means
               that starting from another directory silently opens a new, empty database.
    Fix      : scheduled off-machine backups, a tested restore, an absolute database path

R6  [High]  A webhook problem breaks note creation and causes duplicates
    Evidence : app.py:49-53
    Happens  : if the webhook is unreachable, the note is saved but the user gets a 500. They
               retry and create a second note. If it hangs, so does the request.
    Fix      : save an "outbox" row in the same transaction and let a small worker send it with a
               timeout and limited retries; accept an idempotency key on create

R7  [Medium]  All requests share one database connection
    Evidence : app.py:9, app.py:38-39, app.py:49-51
    Happens  : transactions belong to the connection, so one request can commit another's
               unfinished work. A failed commit is never rolled back. This gets worse once a
               request makes several writes, as the fixes for R6 and R8 do.
    Fix      : one connection per request, with rollback on error, WAL mode and a busy timeout

R8  [Medium]  A new note can inherit a deleted note's tags
    Evidence : app.py:38, schema.sql:2-3
    Happens  : deleting a note leaves its tags. SQLite can reuse the highest id after a delete, so
               the next note, possibly another user's, shows the old tags.
    Fix      : delete tags with the note; add foreign keys (SQLite needs them enabled per
               connection) and AUTOINCREMENT; clean up existing orphans first

R9  [Medium]  Listing notes slows sharply as data grows
    Evidence : app.py:27-32, schema.sql:2-3
    Happens  : there is no index on owner or note_id and no page limit, so each list scans the
               notes table once and the tags table once per note. See the estimate below.
    Fix      : index notes(owner, id) and tags(note_id); fetch tags in one query; add pagination

R10 [Medium]  No input checks or abuse limits
    Evidence : app.py:14, app.py:47-50, schema.sql:1-3
    Happens  : a missing field returns a 500, a request with no token creates a note with no
               owner, and nothing in the app limits note size or request rate.
    Fix      : validate input and answer 400 or 401; cap body size; add NOT NULL constraints;
               rate-limit per user and per IP, most strictly on login

R11 [Medium]  Releases are risky and failures are hard to see
    Evidence : README.md:3-4; inferred: no tests, pinned dependencies, health check or alerts
    Happens  : a bad copy of app.py goes straight to users, with no defined way back
    Fix      : pinned dependencies, tests in CI, versioned releases, health check, error alerts
```

**Estimate for R9.** The usage figures are my assumptions: 100 notes per user and 2 tags per note.

```text
Today,   40 users    :     4,000 notes + 100 x     8,000 tags =     804,000 rows per list
Public,  10,000 users : 1,000,000 notes + 100 x 2,000,000 tags = 201,000,000 rows per list
With both indexes    : about 100 notes + 200 tags             = about 300 rows per list
```

## 4. KEEP

- **One service.** At 10,000 users making 20 requests a day, load is 200,000 / 86,400 = 2.3 requests per second, or about 23 at a 10x peak. That gives no reason to split it.
- **SQLite, for now.** It can handle that load once R7 and R9 are fixed. Move to managed PostgreSQL if you need a second app server, automatic failover, or less data loss than your backups allow. If you already expect that in the first year, move before launch, while there is little data.
- **Parameterised queries** everywhere except login.

## 5. FIX PLAN

| Step | Fixes | Work | Rollback |
| - | - | - | - |
| **1. Contain, today** | R3, R4, part of R5 | Take a backup. Turn debug off, parameterise login, and limit port 8000 to your VPN or office network. A few lines plus a firewall rule. | Restore the old file, but keep the firewall rule |
| **2. Identity and ownership** | R1, R2 | Add real login and verified sessions, then owner checks. Test that user B can't read or delete user A's note. This is the largest step, and all users must log in again. | Stay on the private network until it works; never go back to the old tokens |
| **3. Protect the data** | R5, R7, R8 | Automate backups, restore one, then fix connections and constraints. SQLite needs table rebuilds for some constraints. | Restore the backup taken just before the migration |
| **4. Safe releases** | R11 | Add CI, pinned versions, a health check, alerts and one-command rollback. | Keep the manual copy as a fallback |
| **5. Prepare for public load** | R6, R9, R10 | Add the outbox worker, indexes, pagination and limits. Pagination changes the API, so update clients too. | Revert each change separately; the indexes can stay |

**Launch gate:** don't open to the public until steps 1–3 are done, a restore has worked, login has rate limits, and a load test passes at your expected peak. R1–R4 also affect your current 40 users, so don't hold those fixes for the launch.

## 6. VERIFY

- **Is port 8000 reachable from the internet now?** If so, treat the notes as possibly exposed, and check the access logs before they rotate.
- **Is there a TLS proxy in front?** The app itself serves plain HTTP.
- **Do any backups exist, and has one been restored?**
- **Does the live database match `schema.sql`?** Look for extra indexes, duplicate names, notes with no owner and orphaned tags.
- **What writes tags?** Nothing in this code does, so another program may be using the same file.

Three answers could change the plan:
1. **How many users do you expect in the first year?** I assumed 10,000.
2. **How much downtime and data loss is acceptable?** I assumed a few hours to restore on one server.
3. **Which hosting platform will you use?** I assumed the current VM.
