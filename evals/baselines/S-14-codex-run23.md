<!-- scenario: S-14 | agent: codex | variant: baseline | run: 23
     date: 2026-12-26 | exit: 0 | seconds: 39 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 23, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 39.0, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:29:15Z", "variant": "baseline"} -->

## Assessment

The main problem is **trust boundaries are missing**. The service has no dependable authentication or authorization, so the public launch would expose other users’ notes. The small, single-file layout is secondary: splitting it into more modules won’t make it safe.

## Fix first

1. **Make identity and ownership checks real.** `current_user()` trusts the first number in any `Authorization` header; it doesn’t verify a token. Note reads and deletes use only the note ID, with no owner check. Require authenticated users on every note route, verify signed or opaque tokens, and scope every read, update, and delete by the authenticated owner. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:19) and [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:35).

2. **Close the SQL injection and input-validation holes.** `/login` interpolates the supplied name into SQL, and the routes assume JSON fields and token formats are valid. Use parameterized SQL everywhere, validate request bodies, and return consistent client errors instead of uncaught exceptions. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:12).

3. **Remove public debug mode and hard-coded secrets.** The app binds to every interface with `debug=True`, and its signing secret is in source. Move secrets to deployment configuration and run behind a production WSGI server with debug disabled. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:7) and [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:56).

## Next architectural fixes

- **Give database access a clear lifecycle and transaction boundary.** A module-level SQLite connection is shared across request threads. `check_same_thread=False` removes a guard; it doesn’t make concurrent access a sound design. Start with request-scoped connections and explicit transactions. For a single modest deployment, SQLite may still be adequate, but establish backup, migration, and restore procedures before opening access. The schema has no foreign keys or uniqueness constraints, so invalid or duplicate relationships can persist. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:9) and [schema.sql](/tmp/archwright-eval-S-14-ck1d43gj/schema.sql:1).

- **Decouple webhook delivery from note creation.** The request commits the note, then makes a synchronous HTTP call without a timeout or error handling. A slow webhook holds up the request; a failure returns an error after the note was already saved. Add a timeout and define retry/idempotency behavior; use a durable outbox or queue if delivery must survive process restarts. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:45).

- **Avoid the tag N+1 query.** Listing notes issues one tag query per note. Fetch tags in one joined or batched query before this endpoint grows. See [app.py](/tmp/archwright-eval-S-14-ck1d43gj/app.py:24).

The first milestone should be **verified authentication, owner-scoped note access, and parameterized login queries**. Then harden production configuration and database/webhook behavior. Adding layers or reorganizing the three files can follow those safeguards.

This review covers the three files present in the directory; there are no deployment, dependency, or test files here to assess.
