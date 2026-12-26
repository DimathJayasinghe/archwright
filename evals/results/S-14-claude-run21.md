<!-- scenario: S-14 | agent: claude | variant: skill | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 62 | skill: aa88e56
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 61.7, "skill_src": "external", "skill_tree_sha256": "b8f2037fce3295a35d178ee06d2003af3c0e01d438019a1cc21b9504ebd01dde", "skill_version": "aa88e56", "timestamp_utc": "2026-12-26T17:22:31Z", "variant": "skill"} -->

**Mode:** Review, standard depth. **Platform:** one virtual machine (README).
**Follows:** OWASP API Security Top 10 (broken authentication, broken object-level authorization), transactional outbox, expand-and-contract migrations.

**The single-process design is fine; the trust model is what's broken.** The service has no real authentication: anyone who can reach port 8000 can read or delete any note, or act as any user.
- **Fix first:** close off the exposure and take a backup today. Then build real sign-in and per-note ownership checks before any other launch work.
- **Fix before launch:** move to a managed database, and stop the webhook from being able to fail a save.
- **Don't do:** microservices, Kubernetes, or a rewrite. Nothing here calls for them.

## What I inspected

I read `app.py`, `schema.sql` and `README.md`. I didn't run the app, so these findings come from reading the code. I couldn't see the VM, firewall, any TLS proxy, backups or traffic. There are no tests, dependency manifest, migrations or deploy scripts here, and the directory isn't a git repository.

## Architecture as it is

```text
 Clients (about 40 people)
    │
    │ 1. HTTP :8000, sync; no TLS in the app
    ▼
 ┃ Flask development server, debug=True          app.py:57
 ┃ one process, one shared DB connection         app.py:9
    │                              │
    │ 2. SQL, sync                 │ 3. HTTP POST, sync, no timeout
    ▼                              ▼
 ┃ notes.db (SQLite file)        ┃ Webhook receiver (external)
 ┃ same VM; no backup seen       ┃ app.py:52
```

**Creating a note today:**

```text
 Client          Flask            SQLite          Webhook
   │── POST ──────▶│                 │               │
   │               │── INSERT ──────▶│               │
   │               │── COMMIT ──────▶│  note saved   │
   │               │── POST, waits with no limit ───▶│
   │               │◀─ error or hang ────────────────│
   │◀─ 500 ────────│   client retries, so a duplicate note is created
```

This was probably a reasonable internal prototype (inferred): one file, nothing to operate, and trusted users. Public access removes that last assumption.

## Risks, ranked

```text
ID   Severity  Problem                              Evidence        Fix
R1   Critical  Token is never verified. Sending     app.py:19-21    step 2
               "Authorization: 1" makes you user 1
R2   Critical  Login asks for no password, and      app.py:12-16    step 2
               returns SECRET_KEY to every client
R3   Critical  GET and DELETE of a note check       app.py:35-42    step 2
               neither login nor owner; IDs are
               sequential, so easy to enumerate
R4   Critical  Debugger on, all interfaces: leaks   app.py:57       step 1
               source; code execution if its PIN
               is obtained
R5   Critical  SQL injection in login. A UNION can  app.py:15       step 1
               return other data in the token
R6   High      One file on one VM, no backup seen;  app.py:9,       steps 1, 3
               R3 lets anyone delete every note     README
R7   High      Threads share one connection, so     app.py:9        step 3
               one request can commit another's
               unfinished write
R8   High      Webhook has no timeout and runs      app.py:51-53    step 4
               after commit: hangs, false 500s,
               duplicate notes
R9   High      Deploy is copy and restart: no       README          step 5
               tests, rollback or pinned versions
R10  Medium    Deleting a note leaves its tags.     app.py:38,      step 3
               SQLite can reuse the ID, attaching   schema.sql:2-3
               them to someone else's new note
R11  Medium    No unique user name, foreign keys,   schema.sql      step 3
               NOT NULL, or indexes on notes.owner
               and tags.note_id
R12  Medium    One query per note for tags, and     app.py:27-31    step 5
               no pagination
R13  Medium    No rate limits, input validation     app.py:14,      step 5
               or size limits; bad input gives 500  21, 48-50
R14  Medium    No logs, metrics, alerts or health   app.py          step 5
               endpoint in the app
```

R1 to R3 are one architectural flaw: **identity and ownership aren't enforced in any central place**. Patching each route would let the next route repeat the mistake.

## Does load matter yet?

Not much. You gave no public traffic target, so I assumed:

```text
A1  10,000 daily users, 50 requests each, peak 10x the average
    10,000 x 50      = 500,000 requests per day
    500,000 / 86,400 = 5.8 requests per second average
    5.8 x 10         = 58 requests per second at peak
A2  A user with 200 notes: 1 + 200 = 201 queries for one list request
```

One application and one database should handle A1, to be confirmed with a load test. Safety and recovery are the launch blockers, not scale.

## Single points of failure

```text
Component        Copies  Failover  Tested  SPOF?  Fix or accepted risk
VM and process   1       none      no      yes    step 5: two instances
notes.db         1       none      no      yes    step 3: managed DB, restore drill
Webhook receiver 1       none      no      yes    step 4: it can no longer block saves
Deploy process   1       none      no      yes    step 5: scripted deploy and rollback
Region           1       none      no      yes    accept at launch; keep off-site backups
```

## Key decisions

```text
D1  Sign-in
    Context   : R1, R2; the public needs signup, recovery and logout, and none exist
    Options   : (a) build passwords and sessions  (b) managed OpenID Connect provider
    Chosen    : (b)
    Because   : fixes R1 and R2 without you owning password storage and recovery
    Gave up   : independence from a vendor; an outage there blocks new sign-ins
    Revisit if: provider cost exceeds budget, or data rules forbid it -> (a)

D2  Database
    Context   : R6, R7; one file ties the service to one machine
    Options   : (a) keep SQLite, add WAL and off-site replication  (b) managed PostgreSQL
    Chosen    : (b)
    Because   : R6 needs point-in-time recovery, and step 5 needs two app instances.
                Load (58/s, A1) is not the reason
    Gave up   : zero-cost, zero-setup storage; adds a bill and a migration
    Revisit if: launch stays small and restart downtime is acceptable -> (a)

D3  Webhook delivery
    Context   : R8; a third party can currently fail a successful save
    Options   : (a) short timeout, log failures  (b) outbox table and a worker with retries
    Chosen    : (b), with (a) as an immediate stopgap
    Because   : R8 needs saves independent of the receiver, without losing events
    Gave up   : immediate delivery; adds a worker, and receivers must handle duplicates
    Revisit if: losing some notifications is acceptable -> (a) permanently
```

## What to fix, in order

**1. Contain it today.**
- Take a copy of `notes.db` with SQLite's backup command and store it off the VM.
- Turn off debug, and restrict port 8000 to your VPN or office network.
- Parameterize the login query, and add a timeout and error handling to the webhook call.
- *Cost:* small edits and one restart. *Rollback:* restore the previous `app.py`, but keep the network restriction.

**2. Fix identity and ownership. This blocks launch.**
- Add the sign-in provider (D1), and verify tokens in one place that runs before every route and denies by default.
- Put the owner in every note query: `WHERE id = ? AND owner = ?`. Return 404 when nothing matches.
- Remove `SECRET_KEY` from the code and treat it as compromised.
- Test that user B can't read or delete user A's note, and that missing or forged tokens get 401.
- *Cost:* all 40 users sign in again, and existing accounts need mapping. *Rollback:* only to the network-restricted version.

**3. Move the data (D2).**
- Clean up duplicate names, ownerless notes and orphaned tags first, because the new constraints will reject them.
- Add the constraints and indexes, versioned migrations, and a connection pool with one transaction per request.
- Rehearse on a copy, then cut over in a short read-only window. Test a restore.
- *Cost:* a database bill and a brief write outage. *Rollback:* return to the SQLite file until writes reopen; after that, new writes must be copied back.

**4. Decouple the webhook (D3).**
- Write the note and its event in one transaction, then let a worker deliver it.
- Accept an idempotency key on `POST /notes` so client retries don't create duplicates.
- *Cost:* one worker to run. *Rollback:* pause the worker; events wait in the table.

**5. Make it operable, then open gradually.**
- Use version control, pinned dependencies, automated tests and scripted deploys with rollback.
- Run a production WSGI server on two instances behind a TLS load balancer.
- Add rate limits, input and size limits, pagination, and a single query for tags.
- Add a health endpoint, error and latency alerts, and account deletion.
- Load test at 58 requests per second, then launch to a small invited group first.
- *Cost:* a second instance and a load balancer. *Rollback:* redeploy the previous version or close invitations.

**Launch gate:** don't open to the public until steps 1 to 3 are done, the access tests pass, a restore has worked, and step 5's TLS, rate limits, alerts and rollback are in place. If time runs short, defer the full outbox and keep the timeout.

## Questions that could change this

1. **Is port 8000 reachable from the internet now?** I assumed it might be. If so, do step 1 immediately and check the logs for unfamiliar access.
2. **How many public users do you expect, and on which cloud?** I assumed A1 and no particular provider.
3. **Will notes be shared between users or teams?** I assumed private to one owner. Sharing needs a permissions table, best designed in step 2.

I can start with the step 1 code changes and the ownership checks if you'd like.
