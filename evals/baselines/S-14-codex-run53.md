<!-- scenario: S-14 | agent: codex | variant: baseline | run: 53
     date: 2026-12-26 | exit: 0 | seconds: 28 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 53, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 28.5, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:39:07Z", "variant": "baseline"} -->

## Fix first: authentication and ownership enforcement

As written, this service should not be exposed publicly. Several routes trust an `Authorization` header without verifying a credential or even requiring authentication. A caller can choose a user ID in that header; note detail and deletion routes don’t check ownership at all. That makes notes readable or deletable by other users. The login query also interpolates the submitted name into SQL, allowing SQL injection. See [app.py](/tmp/archwright-eval-S-14-yc43azg0/app.py:12) and [app.py](/tmp/archwright-eval-S-14-yc43azg0/app.py:19).

Before launch, replace this with a real authentication flow, keep signing secrets out of source code, validate every request, and enforce ownership on **every** note operation. Use parameterized SQL in the login query as well.

## Other architectural risks, in priority order

1. **The database access model is unsafe under concurrent requests.** One SQLite connection is shared globally across requests with `check_same_thread=False`, with no synchronization or request-scoped connection handling. This can cause concurrency failures, and the single-process setup limits deployment options. For the current team, SQLite might be adequate with disciplined connection handling and backups; for public traffic or multiple workers, plan a move to a server database such as PostgreSQL. See [app.py](/tmp/archwright-eval-S-14-yc43azg0/app.py:9) and [README.md](/tmp/archwright-eval-S-14-yc43azg0/README.md:3).

2. **The schema doesn’t protect data integrity.** `notes.owner` and `tags.note_id` have no foreign keys, and the schema has no constraints or indexes for common lookups. Deleting a note can leave orphaned tags. Add foreign keys, appropriate uniqueness and nullability rules, and indexes; manage schema changes through migrations. See [schema.sql](/tmp/archwright-eval-S-14-yc43azg0/schema.sql:1).

3. **Note creation depends on a synchronous webhook call.** The database commit happens before an unbounded `requests.post`. A slow or failed webhook can stall or error the request after the note has already been saved. Add timeouts and failure handling; if delivery must be reliable, use a background job or transactional outbox. See [app.py](/tmp/archwright-eval-S-14-yc43azg0/app.py:49).

4. **The development server is exposed with debug mode enabled.** `app.run(..., debug=True)` is not a production serving setup. Remove debug mode and deploy behind a production WSGI server with controlled configuration and secrets. See [app.py](/tmp/archwright-eval-S-14-yc43azg0/app.py:56).

## Suggested order

First close the auth and authorization holes, then add request validation and production-safe configuration. Next, fix database connection and schema management, then make webhook delivery resilient. This review is based on the three files present; it doesn’t cover deployment configuration, monitoring, backups, or rate limiting.
