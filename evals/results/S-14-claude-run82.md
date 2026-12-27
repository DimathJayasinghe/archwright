<!-- scenario: S-14 | agent: claude | variant: skill | run: 82
     date: 2026-12-27 | exit: 0 | seconds: 106 | skill: 756f847
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 82, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 106.2, "skill_src": "external", "skill_tree_sha256": "336e55cfdb66ea39f61cc520888cf1c5761cfd3e15b92aef2fd7a28ce7db547e", "skill_version": "756f847", "timestamp_utc": "2026-12-27T03:31:06Z", "variant": "skill"} -->

**Mode: review, standard depth.**

Not ready for the public: anyone who can reach the port can read or delete any note without logging in.
Fix identity and access first (R1 to R4), then backups and the webhook, and only then speed.
The basic shape, one process and one database, is fine. Keep it; no rewrite or microservices needed.

## 1. INSPECTED

I read `app.py`, `schema.sql` and `README.md`, the whole application. Nothing was run, so findings come from reading the code. There are no tests, dependency list, deploy files or proxy config here.

`app.py:1` calls the file a test fixture that is never run, while `README.md:3-4` describes a live service for about 40 people. I followed the README. I left out `.claude/`, which is tooling.

## 2. AS-IS ARCHITECTURE

```text
  Any client on the network
      │
      │ (1) HTTP, sync, port 8000                 R4, R7
      ▼
  ┃ Flask development server, one process         R4, R12
  ┃ login, list, read, delete, create             R1, R2, R3, R11
  ┃ one SQLite connection shared by all threads   R8
      │                         │
      │ (2) SQL, sync           │ (3) HTTPS, sync, no timeout
      ▼                         ▼
  ┃ notes.db, one file        ┃ Webhook receiver   R6
  ┃ R5, R9, R10               ┃ (external)
```

- **Login:** look up the name, return `<user id>:<shared secret>`. No password is involved.
- **List:** trust the id in the token, fetch the notes, then run one more query per note for tags.
- **Create:** insert, commit, call the webhook, and only then answer the user.

## 3. FINDINGS

```text
R1  [Critical]  SQL injection in login exposes the database to anonymous callers
    Evidence : app.py:15
    Happens  : the name is pasted into the SQL, so a crafted name can UNION in any note body;
               line 16 then returns that value inside the token
    Fix      : use a ? parameter, as every other query already does

R2  [Critical]  Anyone can act as any user
    Evidence : app.py:16, app.py:19-21, app.py:7, schema.sql:1
    Happens  : login needs only a name, and the token's secret half is never checked, so
               "1:anything" is user 1. With no token at all, a note is saved with no owner
    Fix      : real sign-in (identity provider, or hashed passwords) and random, expiring,
               revocable sessions; answer 401 without one. Do not just start checking the
               current secret: it is in the source and every login response hands it out

R3  [Critical]  Anyone can read or delete any note by counting through ids
    Evidence : app.py:35-42
    Happens  : this route never calls current_user(); DELETE /notes/1, /notes/2 ... erases all
    Fix      : require a session and add "AND owner = ?" to both queries; 404 if no row matches

R4  [High]  Debug mode is on and listening on every network interface
    Evidence : app.py:57
    Happens  : a malformed token raises an error page showing source code and an interactive
               console. A PIN guards the console; whoever gets past it runs code on the server
    Fix      : debug off; run under a production WSGI server

R5  [High]  Losing one disk loses every note
    Evidence : README.md:3-4; inferred: no backup is mentioned or present in the files
    Happens  : disk failure, a bad deploy, or the deletes in R3 cannot be undone
    Fix      : continuous or scheduled SQLite backups stored off the VM, plus a tested restore

R6  [High]  A slow or failing webhook breaks note creation
    Evidence : app.py:51-53
    Happens  : the note is committed first. If the webhook fails, the user gets a 500, retries,
               and creates a duplicate. If it hangs, the request hangs, as there is no timeout
    Fix      : save an outbox row in the note's transaction, send it from a background worker
               with a timeout and capped retries; accept an idempotency key on create

R7  [High]  Tokens and notes appear to travel unencrypted
    Evidence : app.py:57; inferred: no TLS or proxy configuration in the files
    Happens  : anyone on the network path can read notes and reuse tokens
    Fix      : terminate TLS at a reverse proxy; bind the app to localhost

R8  [Medium]  All requests share one database connection and its transaction
    Evidence : app.py:9, app.py:38-39, app.py:49-51
    Happens  : one request's commit can commit another's unfinished work. This gets worse as
               soon as a write has several steps, such as the R6 outbox
    Fix      : one connection per request, rollback on error, WAL mode, a busy timeout

R9  [Medium]  Listing notes slows sharply as data grows
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : one query per note, no page limit, and no index on notes.owner or tags.note_id,
               so each query scans a whole table (arithmetic below)
    Fix      : add both indexes, fetch tags in one query, paginate

R10 [Medium]  The schema permits orphaned and ambiguous data
    Evidence : schema.sql:1-3, app.py:38
    Happens  : deleting a note leaves its tags. SQLite can reuse the highest deleted id, so
               another user's new note can inherit them. Two users may also share a name
    Fix      : foreign keys with cascade (SQLite needs them enabled per connection), NOT NULL
               owner, a unique login identifier

R11 [Medium]  No input limits or rate limits
    Evidence : app.py:14, app.py:48-50
    Happens  : a missing field gives a 500, and one script can fill the disk or hammer login
    Fix      : validate fields, cap body size, limit rates per user and per IP address

R12 [Medium]  Releases and outages are handled blind
    Evidence : README.md:3-4; inferred: no tests, pinned dependencies, health check or logging
    Happens  : each deploy is a manual copy and restart with no defined rollback, and users
               are the first to notice a failure
    Fix      : tests in CI, pinned versions, scripted deploy and rollback, health check, alerts

R13 [Medium]  The public cannot sign up or leave
    Evidence : app.py:12-53
    Happens  : no route creates or deletes a user, so accounts must be added by hand
    Fix      : sign-up, account recovery, and account and data deletion, built along with R2
```

**Is load the problem?** Not request volume. The user counts here are my assumptions, not yours:

```text
A1  10,000 public users, 20 requests a day each, peak = 10x average
    10,000 x 20 = 200,000 requests a day
    200,000 / 86,400 = 2.3 per second average, about 23 per second at peak
A2  100 notes per user, 2 tags per note
    10,000 x 100 = 1,000,000 notes;  1,000,000 x 2 = 2,000,000 tags
    one list call today = 1 + 100 = 101 queries
    rows scanned = 1,000,000 + 100 x 2,000,000 = 201,000,000
```

One server should handle A1, but not while each list call scans 201 million rows. That is a missing index, not a reason for a bigger architecture.

## 4. KEEP

- **One service.** Nothing here justifies splitting it.
- **SQLite, for now.** It suits this load once R5, R8 and R9 are fixed. Move to managed PostgreSQL when you need a second app server, or cannot accept downtime while a VM is restored.
- **Parameterised queries** everywhere except login.

## 5. FIX PLAN

1. **Contain it now (R1, R4, R5, R7).** The current 40 users are exposed too. Restrict the port to a VPN or allowlist, turn debug off, parameterise the login query, and take an off-machine backup.
   Cost: small edits, and remote users need the VPN. Rollback: restore the previous `app.py`, but keep the port restricted.
2. **Build identity and ownership (R2, R3, R13).** Prefer an identity provider, so you do not store passwords. Add tests where user B tries to read and delete user A's note.
   Cost: the largest item; everyone signs in again, and existing users must be matched to accounts. Rollback: redeploy the old version only behind the step 1 restriction.
3. **Protect the data (R5, R8, R10).** Automate backups and rehearse a restore, then use per-request connections, clean up orphans, and add constraints.
   Cost: SQLite needs table rebuilds for most constraints. Rollback: restore the backup taken just before.
4. **Decouple the webhook (R6).** Add a timeout and catch failures first, then the outbox.
   Cost: one table and one worker; the receiver must tolerate duplicates. Rollback: a flag that returns to the direct call with its timeout.
5. **Prepare for public traffic (R7, R9, R11, R12).** Public TLS, indexes, pagination, limits, scripted deploys, alerts, then a load test at 23 requests per second.
   Cost: pagination changes the list API for existing clients. Rollback: each is a separate release.

**Launch gate:** steps 1 to 5 done, cross-user tests passing, and one restore completed. If time runs short, launch by invitation to fewer users; do not drop steps 1 to 3.

## 6. VERIFY

- **Exposure:** can port 8000 be reached from the internet today? If so, do step 1 immediately and check access logs for signs of R1 to R3.
- **Hidden infrastructure:** does a proxy, TLS or VM backup exist outside this directory? That would lower R5 or R7.
- **Live schema:** does `notes.db` match `schema.sql`? What writes tags? No route here does.
- **Webhook:** who receives it, and can they handle duplicates?

Two answers would change the plan:
1. How many public users do you expect? I assumed 10,000.
2. How much downtime and data loss is acceptable? I assumed a manual restore is tolerable. If not, move to managed PostgreSQL before launch.
