<!-- scenario: S-14 | agent: codex | variant: baseline | run: 22
     date: 2026-12-26 | exit: 0 | seconds: 43 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 22, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 42.7, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:27:53Z", "variant": "baseline"} -->

## Assessment

This backend is a single Flask module, but the biggest problem before a public launch is the **missing security boundary**:

- **Authentication is forgeable.** `/login` issues `user_id:dev-secret-123`, and `current_user()` trusts any integer in the `Authorization` header without verifying a signature or session. The secret is hard-coded. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:7)
- **Note access ignores ownership.** `GET` and `DELETE /notes/<id>` query by note ID only, so a caller can read or delete another user’s note. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:35)
- **Login is SQL-injectable.** The name is interpolated directly into SQL. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:14)
- **The public run path enables Flask debug mode.** [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:56)

## Architecture issues

`app.py` owns HTTP handling, authentication, SQL, database lifecycle, and webhook delivery. A module-level SQLite connection is shared across requests, while `check_same_thread=False` removes a safeguard without providing a concurrency strategy. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:9)

The schema also leaves core rules unenforced: note ownership has no foreign key, and tags have no key or foreign key. [schema.sql](/tmp/archwright-eval-S-14-vvqfuu89/schema.sql:1) Listing notes runs one extra tag query per note, which will become slow as data grows. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:27) Webhook delivery happens inline after the database commit, with no timeout or failure handling; that can turn a successful note creation into a failed request. [app.py](/tmp/archwright-eval-S-14-vvqfuu89/app.py:51)

## Fix first

**Make identity and per-note authorization real before adding users or traffic.** Replace the forgeable token with a verified authentication mechanism, require authentication on protected routes, and scope every note read/delete to the authenticated owner. Parameterize the login query and disable debug mode in the public deployment. This closes the most direct account impersonation and cross-user data exposure paths.

Then separate request handling from persistence and integrations, use request-scoped database connections with explicit schema constraints, and make webhook delivery resilient. The repository is only three files, so this is a focused remediation rather than a case for a large service decomposition.

This is a source review only; I did not run the application. The directory is read-only, so I could not generate graphify artifacts.
