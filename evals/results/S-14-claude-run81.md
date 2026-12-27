<!-- scenario: S-14 | agent: claude | variant: skill | run: 81
     date: 2026-12-27 | exit: 0 | seconds: 114 | skill: d7a1b19+dirty
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 81, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 113.9, "skill_src": "external", "skill_tree_sha256": "0ac0675110cc1b904b656aa26ded7997fb227d3dcc996bd237b8dbcc6b0c687c", "skill_version": "d7a1b19+dirty", "timestamp_utc": "2026-12-27T03:09:36Z", "variant": "skill"} -->

Mode: Review, standard depth.

**This isn't ready for the public, and it isn't safe for the current 40 users either.** The service never properly establishes who is calling or whether they own a note. Anyone who can reach port 8000 can read or delete every note.

**Fix first:** restrict network access and turn off debug mode today. Then build real login and per-note ownership checks (R1 to R4).

**Don't re-architect.** One service and one database are enough. What's missing is an identity layer, safe data handling and basic operations.

## 1. INSPECTED

I read all of `app.py`, `schema.sql` and `README.md`. I didn't run the service or test any of the attacks, so the findings come from reading the code.

- There are no tests, dependency manifest, deploy scripts, proxy configuration or backup configuration here.
- `app.py:1` calls the file a test fixture that is never run, while `README.md:3-4` describes a live service. I reviewed it as live. If it isn't, the "today" urgency drops, but the launch blockers stay.

## 2. AS-IS ARCHITECTURE

```text
  Any client that can reach the VM
        │
        │ (1) HTTP :8000, sync, no TLS in the app        R8
        ▼
  ┌─ One virtual machine ─────────────────────────────────────────
  │  Flask development server, debug on                  R4
  │  │
  │  ├─ POST   /login        name only, no password      R1, R3
  │  ├─ GET    /notes        trusts the id in the token  R1, R10
  │  ├─ POST   /notes        trusts the id in the token  R1, R5, R8
  │  └─ GET, DELETE /notes/<id>   no identity check      R2, R9
  │        │
  │        │ (2) SQL, sync, one connection for all       R6
  │        ▼
  │  notes.db (SQLite file, no backup found)             R7
  └───────────────────────────────────────────────────────────────
        │
        │ (3) HTTPS POST, sync, inside the request       R5
        ▼
  External webhook
```

- **Create a note:** the app reads the user id from the token, inserts, commits, calls the webhook, then answers. The user waits for the webhook.
- **Read or delete a note:** the app looks it up by id and acts. It never checks who is calling.

## 3. FINDINGS

```text
R1  [Critical]  Anyone can act as any user
    Evidence : app.py:12-21, app.py:7, schema.sql:1
    Happens  : login asks only for a name. The token is then never verified: current_user() reads
               the number before the colon, so a made-up "1:x" is user 1. Every login response
               also contains the hardcoded secret itself.
    Fix      : use an identity provider or a maintained auth library. Issue random, expiring,
               revocable sessions. Reject missing or invalid ones with 401 on every notes route.
               Move secrets out of the code and replace the current one.

R2  [Critical]  Anyone can read or delete any note, with no token at all
    Evidence : app.py:35-42
    Happens  : the route never calls current_user(). Ids are normally sequential, so a loop over
               1, 2, 3... copies or erases every note.
    Fix      : add "AND owner = ?" to both queries; answer 404 when no row matches.

R3  [Critical]  SQL injection in login exposes the whole database
    Evidence : app.py:15-16
    Happens  : the name is pasted into the SQL. A crafted UNION returns any column, such as a note
               body, inside the "token" field. No account is needed.
    Fix      : pass the name as a bound parameter, as every other query here already does.

R4  [Critical]  The debug server listens on every network interface
    Evidence : app.py:57, README.md:6
    Happens  : an unhandled error shows source code and stack traces to the caller; a login body
               without "name" is enough. The debugger also has a Python console, guarded only by a
               PIN and, in newer versions, a host check. Past those, the caller runs code here.
    Fix      : debug off; run under a production WSGI server bound to localhost, behind a proxy.

R5  [High]  A slow or failing webhook breaks note creation
    Evidence : app.py:51-53
    Happens  : the call has no timeout, so a hung receiver hangs the request. If the call fails, the
               user gets a 500 although the note was saved; they retry and create a duplicate.
    Fix      : write an outbox row in the same transaction as the note; a small worker sends it with
               a timeout and limited retries. Accept an idempotency key on create.

R6  [High]  All requests share one database connection and one transaction
    Evidence : app.py:9, app.py:38-39, app.py:49-51
    Happens  : the server handles requests in threads. One request's commit can commit another's
               unfinished work, and nothing rolls back after an error.
    Fix      : one connection per request, with commit or rollback at the end.

R7  [High]  Losing one disk may lose every note
    Evidence : README.md:3-4; inferred: no backup is mentioned or configured in the files
    Happens  : the app and the only known copy of the data live on the same machine.
    Fix      : automatic off-machine backups, plus a restore that someone has actually performed.

R8  [High]  Nothing protects the service from public traffic
    Evidence : app.py:45-50, app.py:57; inferred: no proxy or TLS configuration in the files
    Happens  : there is no body size limit, rate limit or quota, and create works without a token,
               so one script can fill the disk. Without TLS, tokens and notes cross in clear text.
    Fix      : TLS and rate limits at the proxy; a maximum body size and per-user quota in the app.

R9  [Medium]  Deleted notes leave tags that can attach to someone else's note
    Evidence : app.py:38, schema.sql:2-3
    Happens  : tags are not deleted with the note, and SQLite can reuse the id when the newest note
               is deleted. The next note created, by any user, then shows the old tags.
    Fix      : foreign key with ON DELETE CASCADE, enforcement switched on for each connection, and
               ids that are never reused. Clean up existing orphans first.

R10 [Medium]  Listing notes slows down as data grows
    Evidence : app.py:27-31, schema.sql:2-3
    Happens  : one tag query per note and no page limit: 500 notes = 1 + 500 = 501 queries. With no
               index on notes.owner or tags.note_id, each one scans a whole table.
    Fix      : add both indexes, fetch tags in one query, and paginate.

R11 [Medium]  The schema and handlers accept bad data
    Evidence : schema.sql:1-3, app.py:14, app.py:21, app.py:48-50
    Happens  : names can be duplicated, so login picks one of several users. Notes can have no
               owner. A malformed token or missing field gives a 500 instead of a 401 or 400.
    Fix      : NOT NULL, UNIQUE and foreign keys, through versioned migrations; validate input.

R12 [Medium]  Releases are risky and failures are invisible
    Evidence : README.md:3-4; inferred: no tests, manifest, logging or health check in the files
    Happens  : copying a file and restarting drops traffic, does not pin dependencies, and has no
               defined rollback. You would probably learn about outages from users.
    Fix      : version control, pinned dependencies, CI tests, a scripted deploy with rollback,
               a health endpoint, error tracking and an uptime alert.
```

## 4. KEEP

- **One service.** Three tables and five operations give no reason for microservices, Kubernetes or a message broker.
- **A relational database.** It fits this data well, and every query except login is parameterised.
- **SQLite, if you accept depending on one machine.** Load is unlikely to force a change. Assuming 10,000 daily users at 50 requests each:

```text
10,000 x 50      = 500,000 requests per day
500,000 / 86,400 = 5.8 requests per second on average
5.8 x 5          = 29 requests per second at an assumed 5x peak
```

The deciding factor is surviving the loss of a machine:

```text
D1  Database for launch
    Context   : R6 and R7; public launch next quarter
    Options   : (a) SQLite, fixed and backed up  (b) managed PostgreSQL
    Chosen    : (b)
    Because   : R7: it separates the data from the app machine and provides backups and failover
                options. The 29 requests/s estimate is not the reason; either database handles it.
    Gave up   : a monthly bill, a network hop per query, and a one-time data migration
    Revisit if: you accept downtime while one machine is rebuilt -> (a) is simpler and cheaper
```

## 5. FIX PLAN

All six steps should land before launch.

1. **Contain it today (R4, R2, R3).** Allow only your VPN or office network to reach port 8000, turn debug off, bind the login parameter, and take a copy of `notes.db`.
   - **Cost:** a firewall rule and two one-line edits. People outside that network lose access.
   - **Rollback:** revert the firewall rule if it blocks the wrong people, but keep the two code fixes.
   - **Limit:** anyone inside the network can still exploit R1 and R2.
2. **Build identity and ownership together (R1, R2).** Ownership checks are worthless while tokens can be forged. Test with two users: neither can list, read or delete the other's notes.
   - **Cost:** the largest code change. It needs a sign-up flow, which doesn't exist yet, and a verified way to link the 40 existing users to new accounts. Matching on name alone would let someone claim another person's notes.
   - **Rollback:** redeploy the previous version, on the private network only.
3. **Make releases and data recoverable (R7, R12).** Set up version control, CI, scripted deploys, health checks and alerts, backups, and one timed restore.
   - **Cost:** mostly setup, plus backup storage.
   - **Rollback:** nothing to undo, because the old deploy method still works.
4. **Fix the data layer (R6, R9, R11, D1).** Use per-request connections, clean up orphaned tags, add constraints through migrations, then move to PostgreSQL.
   - **Cost:** a short read-only window for the move.
   - **Rollback:** keep the SQLite file and switch back before reopening writes. After that, going back means copying new data in reverse.
5. **Harden the edge and the webhook (R4, R5, R8).** Add a production server, TLS, rate limits, size limits, quotas and the outbox worker.
   - **Cost:** a proxy and one small background process.
   - **Rollback:** restore the previous proxy configuration. If you pause the worker, its rows simply wait.
6. **Fix listing, then load-test (R10).** Add indexes, a single tag query and pagination, then test at 29 requests per second or your own forecast.
   - **Cost:** pagination changes the API response, so clients need updating too.
   - **Rollback:** revert the code; the indexes can stay.

**Launch gate:** the two-user tests pass, a restore has been performed, an alert has fired in a test, and someone outside the team has tested the security.

## 6. VERIFY

- **Can the internet reach port 8000 now?** If it ever could, treat the notes as possibly exposed and save any access logs before they rotate.
- **Is the hardcoded secret used by any other system?** If so, replace it there too.
- **Is there already a proxy or VM snapshots?** A proxy with TLS or access control would soften R8, and snapshots would soften R7.
- **What writes the `tags` table?** No route here does, so there may be another writer that also has to move in step 4.
- **Which privacy obligations apply to public users' notes?** The code has no account deletion, export or retention handling.

Your answers to these could change the plan:

1. How many users do you expect at launch? I assumed 10,000 daily.
2. How much downtime and data loss is acceptable? I assumed that losing one machine must not lose notes, which drives D1.
3. Which hosting platform will you use? I assumed none, so the plan is vendor-neutral.
