<!-- scenario: S-14 | agent: claude | variant: baseline | run: 22
     date: 2026-12-26 | exit: 0 | seconds: 27 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "claude", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 22, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 26.7, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:27:37Z", "variant": "baseline"} -->

**Don't open this to the public yet: it has no working authentication or access control.** Fix that first. The overall shape (one process, one SQLite file) is fine for now and doesn't need a redesign. I read all three files but didn't run anything.

## Fix now, even for the 40 current users
These are exploitable by anyone who can reach port 8000.

1. **Anyone can be any user.** `current_user()` trusts the number before the colon and never checks the rest (`app.py:19-21`), so `Authorization: 1:x` makes you user 1. Login also asks only for a name, and the schema has nowhere to store a credential.
2. **Anyone can read or delete any note.** `/notes/<id>` never checks the user or owner (`app.py:35-42`), and IDs are easy to guess.
3. **Login has SQL injection.** The name is pasted into the query (`app.py:15`). Because the result is returned in the token, an attacker can use it to read data from any table.
4. **The debugger is exposed on all interfaces** (`app.py:57`). It leaks source code on errors, and its console can run code on the server, protected only by a PIN.
5. **The secret is given to every user.** It's hardcoded and included in each token (`app.py:7,16`). Treat it as compromised.

**Today:** turn off debug, restrict the port to your VPN or internal network, and parameterize the login query. Then fix authentication and ownership checks.

## Fix before launch
- **Authentication:** I'd use a hosted identity provider or established login library, with server-side sessions or signed, expiring tokens. That avoids building password resets and email verification yourselves.
- **Authorization:** require a user on every notes route and put `AND owner = ?` in every note query. Return 404 for other people's notes. Test that user A can't read or delete user B's notes.
- **Webhook:** note creation waits on an outside service with no timeout (`app.py:52`). If the call fails, the user gets an error although the note was saved, so a retry creates a duplicate. Save a "pending notification" row in the same transaction and let a small worker send it.
- **Database connection:** all threads share one connection (`app.py:9`), so one request can commit another's unfinished work. Use one connection per request, roll back on errors, and turn on WAL mode and a busy timeout.
- **Data integrity:**
  - Deleting a note leaves its tags behind. SQLite can reuse the deleted ID, so **a new note can inherit someone else's tags**.
  - Add foreign keys with cascading deletes and enable `PRAGMA foreign_keys` on each connection. Also add `NOT NULL` on owners and a unique constraint on user names.
- **Operations:** use a production WSGI server behind HTTPS, with input validation, size and rate limits, and error logging. Set up automated off-machine backups and test a restore. Replace file copying with version control, repeatable deploys, and schema migrations.

## Can wait
- **Listing notes:** it runs one tag query per note (`app.py:29-30`). This is tolerable on local SQLite, but use a join, pagination, and indexes on `notes(owner)` and `tags(note_id)` as data grows.
- **Postgres:** move when you need a second app server, failover, or more write throughput than SQLite can handle. If you already know you'll need one of those at launch, migrate beforehand.
- **Microservices, Kubernetes, or a rewrite:** nothing here justifies them.

## Decision for you
Will public users be isolated individuals, or will they share notes within teams? The code has only a single owner per note. If you need teams, add that to the data model before writing the ownership checks, because it changes every query.

I can start with the "today" fixes and ownership checks, which are small changes to `app.py`. The ownership checks won't protect anything until token verification is fixed too.
