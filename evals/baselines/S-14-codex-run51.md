<!-- scenario: S-14 | agent: codex | variant: baseline | run: 51
     date: 2026-12-26 | exit: 0 | seconds: 38 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 51, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 38.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:37:57Z", "variant": "baseline"} -->

## Launch blockers

1. **Authentication and authorization are not implemented safely.** In [app.py](/tmp/archwright-eval-S-14-_yjmsjm2:12), login accepts a name without a password and builds a token from a hardcoded secret. `current_user()` only parses the token’s first field; it never verifies the secret or checks that the user exists ([line 19](/tmp/archwright-eval-S-14-_yjmsjm2:19)). Note reads and deletes use only the note ID, without checking ownership ([line 35](/tmp/archwright-eval-S-14-_yjmsjm2:35)). A caller can forge identity, read another user’s note, or delete it.

2. **Login is vulnerable to SQL injection.** The name is interpolated into SQL at [app.py:15](/tmp/archwright-eval-S-14-_yjmsjm2:15). Use parameterized queries, and replace name-only login with a real identity and credential flow.

3. **The app runs in Flask debug mode on all interfaces.** [app.py:56–57](/tmp/archwright-eval-S-14-_yjmsjm2:56) starts the development server with `debug=True`. That is unsuitable for a public deployment. Put production serving and configuration outside the app module, and load secrets from managed configuration rather than source code ([app.py:7](/tmp/archwright-eval-S-14-_yjmsjm2:7)).

## Architecture concerns

The whole service is a single module with HTTP handlers directly owning SQL, authentication, and webhook behavior. A process-global SQLite connection is shared across requests with `check_same_thread=False` ([app.py:9](/tmp/archwright-eval-S-14-_yjmsjm2:9)); that sidesteps SQLite’s thread check without defining safe connection or transaction handling. The schema has no foreign keys, uniqueness constraints, or indexes ([schema.sql](/tmp/archwright-eval-S-14-_yjmsjm2/schema.sql)). This can work for a small private service, but it leaves correctness and access rules scattered through route code and will make public-facing changes harder to verify.

The synchronous webhook call happens after the note is committed and has no timeout ([app.py:51–52](/tmp/archwright-eval-S-14-_yjmsjm2/app.py:51)). If it hangs or fails, the request can stall or return an error even though the note already exists. Also, listing notes makes one extra tags query per note ([app.py:27–31](/tmp/archwright-eval-S-14-_yjmsjm2/app.py:27)), which will scale poorly.

## What to fix first

**First, close the authorization holes before exposing any route publicly.** Require verified authentication on every protected endpoint, enforce ownership in the database query for read/delete, and stop accepting identity from an unverified token. Then fix SQL injection and remove debug mode and hardcoded secrets.

After that, make the service easier to operate safely: define connection and migration strategy, add schema constraints and indexes, add request validation and consistent error handling, and decouple webhook delivery with bounded retries or an outbox. Keep SQLite only if its single-writer behavior and backup/restore plan fit the expected public workload; otherwise plan a database migration before launch.

The repository contains only `app.py`, `schema.sql`, and a short README, so this review cannot confirm deployment configuration, tests, monitoring, or backup procedures.
