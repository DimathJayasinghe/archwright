<!-- scenario: S-14 | agent: claude | variant: baseline | run: 23
     date: 2026-12-26 | exit: 0 | seconds: 29 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 23, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 28.6, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:29:04Z", "variant": "baseline"} -->

The main problem is that **the service has no real identity or access control**. Anyone who can reach port 8000 can act as any user, and can read or delete any note without logging in. Fix that first, and don't wait for the launch, because it already affects your 40 users.

The single process and SQLite file are not the problem, so I wouldn't start with a rewrite, a service split or a database move. I read all three files but didn't run anything.

## Fix now
1. **Tokens are never checked.** `current_user()` trusts the number before the colon (`app.py:21`), so `Authorization: 1` makes you user 1.
2. **Notes have no ownership check.** GET and DELETE on `/notes/<id>` never call `current_user()` (`app.py:36-42`). IDs are guessable integers, so anyone can loop through and wipe every note.
3. **Login proves nothing.** It asks only for a name, and that name goes straight into the SQL (`app.py:15`), so it is also injectable. The `users` table has no credential column.
4. **Login gives away the secret.** Every token contains `SECRET_KEY` (`app.py:16`), which is also hardcoded. Treat it as compromised and never use it to sign anything.
5. **Debug mode listens on all interfaces** (`app.py:57`). Errors expose source code, and the debugger can run code on the server if someone gets past its PIN.

**Today:** turn debug off and restrict the port to your VPN or internal network.

**Then build one access layer:**
- **Login:** use an identity provider (OIDC) rather than storing passwords yourself. Link your existing users to their new logins through a controlled invite, not by matching names, which aren't unique.
- **Sessions:** issue random tokens, store their hashes in a `sessions` table, and give them an expiry. This also lets you revoke them.
- **Default deny:** require a valid session on every route except login, using a `before_request` hook.
- **Ownership:** put `AND owner = ?` in every query for a single note, and return 404 if nothing matches.

## Fix before launch
- **Webhook inside the request** (`app.py:52`): it runs after the commit with no timeout. If the receiver is slow, note creation hangs. If it's unreachable, the user gets a 500 for a note that was saved, and a retry creates a duplicate. Write the event to an `outbox` table in the same transaction and have a small worker deliver it.
- **Schema without integrity rules:** deleting a note leaves its tags behind, and SQLite can reuse the ID of a deleted newest note. A new note could therefore **inherit another user's tags**. Add `NOT NULL`, unique identities and foreign keys with cascade, and set `PRAGMA foreign_keys=ON` on each connection. Clean up existing orphaned tags first.
- **One database connection shared by all threads** (`app.py:9`): concurrent requests share the same transaction state. Use one connection per request, with WAL mode and a busy timeout.
- **Deployment and recovery:** run under a production server such as Gunicorn, behind TLS. Add versioned migrations, a rollback path, and automated backups with a tested restore. I saw no tests, so start with "user A cannot read or delete user B's note".
- **Public abuse:** add rate limits, request size limits and input validation. Missing fields currently cause a 500.
- **Listing notes** (`app.py:27-31`): this runs one tag query per note, with no indexes or pagination. Use a join, index `notes(owner)` and `tags(note_id)`, and add a page limit.

## What can stay
- **One application:** at this size, splitting it up adds failure modes and solves nothing. A few modules (auth, notes, database) are enough.
- **SQLite:** it can handle a modest public launch on one machine. Move to Postgres if you need multiple app servers, failover, or more write throughput than load tests show SQLite can handle. If you already know you'll need one of those at launch, move before you have public data.

## Launch gate
Don't open it up until the access layer is in place, the cross-user tests pass, and you've restored a backup successfully.

Two answers could change this plan: **is port 8000 reachable from the internet today, and how many public users do you expect?** If it is reachable, close it now and assume the notes may have been read or altered. The user count mainly affects the SQLite decision.

I can start with the access layer and its tests if you'd like.
