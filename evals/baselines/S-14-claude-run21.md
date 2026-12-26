<!-- scenario: S-14 | agent: claude | variant: baseline | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 28 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 28.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:21:57Z", "variant": "baseline"} -->

**Don't open this to the public yet: the service has no working authentication or authorization.** The basic shape (one process, one SQLite file) is fine and can stay. I reviewed this by reading all three files and didn't run the app.

## The main problem: nothing establishes who the caller is
- **Identity can be forged:** `current_user()` trusts the number before the colon and never checks the rest (`app.py:19-21`). Sending `Authorization: 1` makes you user 1.
- **Login proves nothing:** it asks only for a name, and the schema has no credentials. It also returns `SECRET_KEY` inside every token (`app.py:16`).
- **Login is open to SQL injection:** the name is pasted into the query (`app.py:15`).
- **Notes aren't protected:** reading or deleting a note by ID never checks the caller (`app.py:35-42`). IDs are sequential, so anyone can loop through and read or delete everything.
- **Anonymous writes work:** without a token, `POST /notes` saves a note with no owner.

## What to fix first

**1. Now, because your 40 users are already exposed**
- Turn off `debug=True` on `0.0.0.0` (`app.py:57`). It exposes tracebacks and an interactive Python console protected only by a PIN, which can lead to code execution on the VM.
- Restrict the service to your VPN or internal network until step 2 is done.
- Parameterize the login query.

**2. Before launch: build one identity boundary**
- Use an established sign-in provider (OIDC) rather than building passwords, resets and MFA yourself.
- After sign-in, issue random, expiring session tokens and store only their hashes. This removes the need for `SECRET_KEY`. Rotating it now wouldn't help, because it is never checked.
- Require a valid session on every notes route, and put the owner in the query itself: `WHERE id = ? AND owner = ?`. Return 404 if nothing matches.
- Test that user A cannot read or delete user B's notes.

**3. Before launch: make it reliable**
- **Webhook:** `requests.post` has no timeout and runs inside the request (`app.py:52`). If the receiver hangs, so does note creation. If it fails, the user gets a 500 although the note was saved, and a retry creates a duplicate. Add a short timeout and catch errors now. If delivery must be guaranteed, write to an outbox table in the same transaction and send from a worker.
- **Database connection:** all threads share one connection, and therefore one transaction (`app.py:9`). One request can commit another's unfinished work. Use one connection per request, with WAL mode and a busy timeout.
- **Schema:** add foreign keys (SQLite needs `PRAGMA foreign_keys=ON`), `NOT NULL`, unique user identities, and indexes on `notes.owner` and `tags.note_id`. Deleting a note currently leaves its tags behind, and SQLite can reuse the ID, so a new note could inherit someone else's tags.
- **Operations:** run a production WSGI server behind TLS, with rate limits, request size limits, and off-machine backups you have tested restoring. Put the code in version control if it isn't already (this directory isn't a git repo), and script deployment with a rollback.

**4. Can wait**
- Replace the per-note tag query (`app.py:30`) with a join. Add pagination at the same time, or before launch if you expect large accounts.

## What not to change
Don't add microservices, Kubernetes or a message broker, and don't move to Postgres just because you're going public. Switch to Postgres when you need a second app server, can't accept a single VM's downtime, or see sustained write-lock contention. Splitting `app.py` into modules is also optional at 57 lines.

## Questions for you
- **Are notes private to their owner?** I assumed so because the list endpoint filters by owner. If teammates should share notes, you need a workspace and membership model, which is much easier to add before launch.
- **Can you use an external sign-in provider?** If not, step 2 grows to include password storage, resets and account recovery.

I'd start with the three fixes in step 1, plus owner checks and the webhook timeout. The owner checks only become real protection once step 2 replaces the forgeable tokens. Want me to make those changes?
