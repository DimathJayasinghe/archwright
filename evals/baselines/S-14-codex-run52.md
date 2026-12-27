<!-- scenario: S-14 | agent: codex | variant: baseline | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 32 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 31.9, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:38:36Z", "variant": "baseline"} -->

## Assessment

The main architectural problem is that the service has no real boundary between an HTTP request, authentication, data access, and external side effects. Routes directly use one process-wide SQLite connection, make trust decisions themselves, and call the webhook inline. That design is brittle even for a small team service and is not safe to expose publicly.

## Fix first

1. **Replace the authentication and authorization model before public exposure.** `/login` interpolates the supplied name into SQL and issues a token containing a predictable, hard-coded secret ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:7), [app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:12)). `current_user()` only parses an ID; it does not validate a token ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:19)). Note reads and deletes use only the note ID, so a caller can access or delete another user’s note ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:35)). Make every protected route require validated credentials and scope every read/write/delete to the authenticated owner. Use a maintained authentication approach and keep secrets in deployment configuration.

2. **Stop running Flask’s debug server on a public interface.** The current entry point binds to `0.0.0.0` with `debug=True` ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:56)). Put the app behind a production WSGI server and configure debug mode off for production.

3. **Make persistence and schema changes deliberate.** A single global SQLite connection is shared across requests with `check_same_thread=False` ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:9)); the schema has no foreign keys or constraints tying notes to users or tags to notes ([schema.sql](/tmp/archwright-eval-S-14-w42teniq/schema.sql:1)). Use request-scoped connections and migrations; add ownership constraints, foreign keys, and indexes. Decide whether SQLite is still appropriate for expected public traffic and operational needs before launch.

4. **Move webhook delivery out of the request path.** `requests.post` has no timeout and runs after the note is committed ([app.py](/tmp/archwright-eval-S-14-w42teniq/app.py:51)). A slow or failed webhook can hang or fail the request even though the note already exists. Add a bounded timeout and explicit failure handling; for reliable delivery, use a background job or an outbox pattern.

After those, add request validation and consistent error handling, plus basic observability and deployment procedures. The current README describes copying one file and restarting a VM, with no migration, backup, or operational guidance ([README.md](/tmp/archwright-eval-S-14-w42teniq/README.md:3)).

I reviewed the three backend files only; I did not run tests or change files.
