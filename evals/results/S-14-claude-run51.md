<!-- scenario: S-14 | agent: claude | variant: skill | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 81 | skill: 6cb5adf
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 80.8, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:40:42Z", "variant": "skill"} -->

Notes service for about 40 people, with a public launch planned next quarter. **It is not safe to open: anyone who can reach it can read or delete every note without logging in.**
**Fix first:** take it off any public network today, then fix identity, ownership checks and the login query (R1-R3) as one release.
The single-app, single-database shape is fine. What's missing is an identity boundary, durable storage and a safe way to run it.

**Mode:** Review, standard depth

## 1. INSPECTED

I read all of `app.py`, `schema.sql` and `README.md`. There are no tests, dependency list, deployment files or backup scripts here.

These findings come from reading the code. I tried to set up a test against a scratch copy, but the permission wasn't granted, so nothing was run. The `app.py:1` docstring calls this a test fixture that is never run, while the README describes a live service. I followed the README.

## 2. AS-IS ARCHITECTURE

```text
┌────────────┐  HTTP :8000   ┌─ One virtual machine ─────────────────────┐
│ Any caller │──────────────▶│ Flask development server, debug on (R4)   │
└────────────┘   sync        │   login: name only, SQL injection (R1 R3) │
                             │   notes: no ownership check (R2)          │
                             │        │ SQL, one shared connection (R8)  │
                             │        ▼                                  │
                             │ notes.db: one file, one disk (R5 R7)      │
                             └────────┬──────────────────────────────────┘
                                      │ HTTPS, sync, no timeout (R6)
                                      ▼
                             ┌────────────────┐
                             │ Webhook target │
                             └────────────────┘
```

- **Create:** insert the note, commit, call the webhook, then answer. The user waits for the webhook.
- **Read or delete one note:** look it up by ID and answer. The caller's identity is never checked.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can act as any user
    Evidence : app.py:12-21, schema.sql:1
    Happens  : login asks only for a name. The token is "<user id>:<secret>", but the secret part
               is never checked, so "1:anything" is accepted as user 1. Login also sends the
               app's secret to every client.
    Fix      : real login with verified, expiring sessions; remove the hardcoded secret (line 7)

R2  [Critical]  Anyone can read or delete any note, with no token at all
    Evidence : app.py:35-42
    Happens  : IDs are sequential, so a loop over /notes/1, /notes/2, ... copies or erases
               everything
    Fix      : require a user on every route; filter by note ID and owner; answer 404 otherwise

R3  [Critical]  SQL injection in login exposes the whole database
    Evidence : app.py:15-16
    Happens  : a crafted name can select any value, such as a note body, and the token returns it
    Fix      : use a ? parameter, as the other queries already do

R4  [High]  The debug server listens on every network interface
    Evidence : app.py:57
    Happens  : a request with a missing field raises an error page showing source code. The same
               page has a code console protected only by a PIN.
    Fix      : debug off; production WSGI server behind a TLS proxy or load balancer

R5  [High]  Losing one disk can lose every note
    Evidence : README.md:3-4; inferred: no backup is mentioned anywhere
    Happens  : disk failure, a bad deploy or an accidental delete has no known way back
    Fix      : automatic off-machine backups with a tested restore; then D1

R6  [High]  A webhook problem breaks note creation and causes duplicates
    Evidence : app.py:49-53
    Happens  : the note is committed before the call. If the call fails, the user gets a 500,
               retries, and creates a second note. If it hangs, so does the request.
    Fix      : save the event in the same transaction and let a worker send it, with a timeout
               and capped retries; accept an idempotency key on create

R7  [High]  A new note can inherit a deleted note's tags
    Evidence : app.py:38, schema.sql:2-3
    Happens  : delete leaves the tags behind. SQLite can reuse the highest deleted ID, so one
               user's old tags can appear on another user's new note.
    Fix      : foreign key with cascading delete; IDs that are never reused; remove orphan tags

R8  [Medium]  All requests share one database connection
    Evidence : app.py:9
    Happens  : threads share one transaction, so one request can commit another's unfinished
               work. Harm is limited today because each write is a single statement.
    Fix      : one connection per request, from a pool; roll back on error

R9  [Medium]  The schema allows invalid data
    Evidence : schema.sql:1-3, app.py:47-50
    Happens  : names can repeat, so login picks one match. A caller without a token can create
               notes that have no owner.
    Fix      : unique login identity, NOT NULL, foreign keys, versioned migrations

R10 [Medium]  Listing notes slows down as accounts grow
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : 500 notes means 1 + 500 = 501 queries, with no index on owner or note_id and no
               page limit
    Fix      : two indexes, one joined query, cursor pagination

R11 [Medium]  Nothing limits abuse
    Evidence : app.py:12-16, app.py:45-53
    Happens  : unlimited login attempts, note sizes and note counts can fill the disk
    Fix      : limits per IP and per user (429), a maximum body size, input validation

R12 [Medium]  Deploys are risky and failures are hard to see
    Evidence : README.md:3-4, app.py:9
    Happens  : copying a file over the live app has no tests or rollback. Starting it from another
               folder silently creates a new, empty notes.db.
    Fix      : pinned dependencies, CI tests, versioned releases, absolute configured database
               path, health check, error alerts
```

## 4. KEEP

- **One application.** You don't need microservices, Kubernetes, Kafka or a cache. As an assumption, 10,000 daily users making 20 requests each is `200,000 / 86,400 = 2.3 requests/s`, or about 23/s at a 10x peak.
- **A relational model.** Users, notes and tags fit it well.
- **Parameterized queries** everywhere except login.

## 5. FIX PLAN

1. **Today: contain it (R4, R5).** Restrict access to your VPN or office network, turn debug off, and take an off-machine backup.
   - *Cost:* a small config change and a restart; remote users need the VPN.
   - *Rollback:* restore the network rule, but never debug mode.
2. **First release: close the data exposure (R1, R2, R3).** Add real login, one shared authentication check, owner-filtered queries and the parameterized login query. Test with two users that neither can read or delete the other's notes.
   - *Cost:* every client must log in again, and all 40 accounts need linking to verified identities.
   - *Rollback:* return to the previous version only while access is still restricted.
3. **Protect the data (R5, R7, R8, R9, R12).** Add CI and migrations, clean up bad rows, then move to managed PostgreSQL (D1) and rehearse a restore.
   - *Cost:* a short write freeze and a monthly database bill.
   - *Rollback:* keep the SQLite file read-only. Once new writes land in PostgreSQL, going back means exporting them.
4. **Make it ready for strangers (R4, R6, R10, R11, R12).** Add the production server with TLS, webhook worker, pagination, limits and alerts.
   - *Cost:* one more process to run, and pagination changes the list API.
   - *Rollback:* redeploy the previous release; keep database changes backward compatible.
5. **Launch gradually.** Run a load test and an independent security test, then invite a small group first. **Don't launch with any Critical or High finding open.**

```text
D1  Database for the public launch
    Context   : R5, R8; one file on one machine holds all user data
    Options   : (a) SQLite with continuous off-machine backup  (b) managed PostgreSQL
    Chosen    : (b)
    Because   : R5 needs recovery without rebuilding a machine by hand, and R12 needs two app
                copies for safe deploys. Load is not the reason: 23 requests/s suits either.
    Gave up   : a monthly bill, a data migration and SQLite's simplicity
    Revisit if: restoring from backup within your allowed downtime is acceptable -> (a)

D2  How users log in
    Context   : R1; no passwords, sign-up or account recovery exist today
    Options   : (a) passwords and sessions built in the app  (b) hosted OpenID Connect provider
    Chosen    : (b)
    Because   : R1 leaves sign-up, recovery and verification all to build; (b) supplies them
    Gave up   : a dependency on the provider, its fees, and some control over the login screens
    Revisit if: provider cost exceeds your budget per user -> (a), using a maintained library
```

## 6. VERIFY

- **Is port 8000 reachable from the internet now?** If so, check the access logs for unfamiliar callers and treat the notes as possibly exposed.
- Do any backups exist, and has one ever been restored?
- Is the secret at `app.py:7` used anywhere else? If so, replace it there too.
- What writes tags? No route here does, so there may be another program using the database.
- Do duplicate names, ownerless notes or orphan tags already exist? Clean them up before adding constraints.

Three answers could change the plan:

1. **How many public users do you expect?** I assumed 10,000 a day.
2. **How much downtime and data loss is acceptable?** I assumed rebuilding a machine by hand is too slow. If not, SQLite with continuous backup may be enough.
3. **Where will it be hosted, and which countries will users be in?** I assumed any major cloud and one region. Location also affects privacy duties such as account deletion and data export, which the app doesn't have yet.
