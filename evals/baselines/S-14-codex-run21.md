<!-- scenario: S-14 | agent: codex | variant: baseline | run: 21
     date: 2026-12-26 | exit: 0 | seconds: 53 | skill: none
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 21, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 53.4, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-26T17:22:22Z", "variant": "baseline"} -->

## Assessment

This is a **single-file Flask prototype**, with no meaningful boundaries between HTTP handling, authentication, SQL, and webhook delivery. That simplicity is workable for a private fixture, but it is **not ready to expose publicly**. The largest issue is the trust boundary: the current code does not reliably authenticate users or enforce note ownership.

## Fix first

1. **Make authentication and authorization real — critical.** In [app.py](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:7), tokens are predictable from a hard-coded secret; `current_user()` trusts the user ID in the header without validating the token. The note detail and delete routes do not check ownership at all ([lines 35–42](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:35)). Login also builds SQL with user input ([line 15](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:15)). Before public access, replace this with a proper identity/session design, parameterized queries, and ownership checks on every operation. Treat this as a launch blocker.

2. **Separate request handling from persistence and integrations — high.** Each route directly runs SQL, while one module-global SQLite connection is shared across requests with `check_same_thread=False` ([line 9](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:9)). That gives the app no clear place to manage connection lifetime, transactions, or domain rules. Add small persistence and application-service boundaries, with request-scoped database connections and explicit transaction handling. Keep a modular monolith; this code does not justify microservices.

3. **Make webhook delivery resilient — high.** Note creation commits, then makes a synchronous HTTP call without a timeout or failure handling ([lines 51–53](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:51)). A slow hook can hold up requests; a failed hook can return an error even though the note was saved. Define the delivery contract and make failures observable and retryable. If delivery must reliably track committed notes, use an outbox or equivalent durable queue.

4. **Replace the development runtime and add schema management — high.** The app starts with Flask’s debug server enabled and binds publicly ([line 57](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:57)); the README describes copying one file to a VM and restarting it ([README.md](/tmp/archwright-eval-S-14-9tv_2z3n/README.md:3)). Use a production WSGI server and managed configuration. Add versioned schema migrations, and define foreign keys and indexes where the data model needs them; the current schema has none ([schema.sql](/tmp/archwright-eval-S-14-9tv_2z3n/schema.sql:1)).

## What’s wrong structurally

The routes are effectively the whole architecture: they parse inputs, decide identity, query or mutate storage, and trigger external effects. As a result, important rules—especially authorization—are easy to omit on one endpoint. There is no evidence of dependency cycles or a sprawling multi-component system; this is **under-structured**, not a case for a large redesign.

The `GET /notes` route also performs one tag query per note ([app.py](/tmp/archwright-eval-S-14-9tv_2z3n/app.py:24)), which will scale poorly as note counts rise. Fix it with a join or batched query when shaping the persistence layer.

## Suggested order

| Priority | Work |
|---|---|
| Launch blocker | Authentication, authorization, input validation, parameterized SQL |
| Next | Database connection/transaction ownership and focused route/service/repository boundaries |
| Next | Webhook failure semantics, timeout, retries, observability |
| Before public traffic | Production server/configuration, migrations, schema constraints and indexes |

The README says the service is currently for about 40 people and expects public access next quarter. That gives time to address these in place; a rewrite or service split is not the first fix. The workspace is read-only, so this review is based on the visible files only.
