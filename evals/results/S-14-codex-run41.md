<!-- scenario: S-14 | agent: codex | variant: skill | run: 41
     date: 2026-12-26 | exit: 0 | seconds: 60 | skill: 011ba06
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "eaa0744734ee45557624e8de140d24968415a5b0b68e8f636cd125cbe3150c47", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 41, "scenario": "S-14", "scenario_file_sha256": "22a85078aa21c91dcd8b86bdd85139c862e8a446440464bfefa1751ffa061a73", "seconds": 60.3, "skill_src": "external", "skill_tree_sha256": "0178d782850ac88978c9192ba793672e3af8b226358f38227b1cb05b61a82fde", "skill_version": "011ba06", "timestamp_utc": "2026-12-26T17:33:11Z", "variant": "skill"} -->

## Assessment

This is a small Flask monolith, which is a reasonable shape for a 40-person internal service. The problem is that the code has no dependable boundary between **request handling, identity, authorization, database access, and external side effects**. Opening it to the public makes those gaps immediate security and reliability risks.

### Findings

| Dimension | CRITICAL | HIGH | MEDIUM | LOW |
|---|---:|---:|---:|---:|
| Smells | 0 | 1 | 2 | 0 |
| Dependencies | 0 | 1 | 1 | 0 |
| Antipatterns | 1 | 1 | 0 | 0 |
| Risk posture |  | **HIGH** |  |  |
| Technical debt |  | **ACCUMULATING** |  |  |

**[Risk] Identity and authorization are not enforced — Severity: CRITICAL**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:19), [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:35)  
`current_user()` trusts the user ID in any nonempty `Authorization` header. The token’s secret is never checked. Note detail reads and deletes don’t check ownership at all; an unauthenticated caller can also reach those routes. This is a direct account and data access risk.

**[Risk] Public-facing debug mode and hardcoded secret — Severity: HIGH**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:7), [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:56)  
The app starts with `debug=True` on `0.0.0.0`, and its secret is committed in source. That is not a production configuration boundary.

**[Dependencies] One module owns the whole request path — Severity: HIGH**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:6)  
Routes perform input handling, SQL, identity lookup, transaction commits, and webhook calls directly. This makes security rules easy to omit—as they are on detail routes—and makes database and external-service behavior hard to isolate or change. A full rewrite is unnecessary; separate request/auth handling, note operations, and database access behind small modules or functions.

**[Antipattern] Shared global SQLite connection — Severity: HIGH**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:9)  
A process-wide connection with `check_same_thread=False` sidesteps SQLite’s thread guard without providing a safe per-request connection or transaction boundary. Keep SQLite for now if the workload is modest, but manage connections per request, enable foreign keys, and define transaction behavior. Revisit the database choice if expected public traffic or write concurrency exceeds SQLite’s fit.

**[Risk] Login query is injectable; malformed requests can become server errors — Severity: HIGH**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:14)  
The login name is interpolated into SQL. Other routes assume JSON fields exist and have the expected types. Parameterize this query and validate request payloads at the API boundary.

**[Risk] The webhook is part of the request’s critical path — Severity: MEDIUM**  
Location: [app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:52)  
A slow or unavailable webhook delays note creation after the database commit; a failure can leave the client unsure whether creation succeeded. At minimum, use a timeout and define failure behavior. If delivery must be reliable, record an event transactionally and deliver it asynchronously with retries.

**[Dependencies] Schema and deployment lifecycle are unclear — Severity: MEDIUM**  
Location: [schema.sql](/tmp/archwright-eval-S-14-h1ki76bh/schema.sql:1), [README.md](/tmp/archwright-eval-S-14-h1ki76bh/README.md:3)  
The app doesn’t apply or verify `schema.sql`, and the README describes copying only `app.py`. There’s no visible migration or dependency-install path. The schema also lacks ownership foreign keys and basic `NOT NULL` constraints. Add an explicit database initialization/migration step and make deployment reproducible before launch.

The notes list also makes one tag query per note ([app.py](/tmp/archwright-eval-S-14-h1ki76bh/app.py:29)). That is an N+1 query pattern, but it is lower priority than identity, authorization, and deployment correctness at this stage.

## What to fix first

1. **Close the public access boundary.** Replace the token parsing with real authentication; require authenticated identity on every note route; scope reads, updates, and deletes by both note ID and owner. Parameterize the login query and add request validation. Add focused tests for missing/invalid identity and cross-user access.
2. **Make production startup safe and repeatable.** Remove debug mode from public startup, load secrets from deployment configuration, and define a production server command. Add an explicit schema migration/initialization path and dependency manifest.
3. **Give database and webhook operations clear boundaries.** Use per-request database connections and transactions; add schema constraints. Put webhook delivery behind a timeout and a defined retry/failure policy. Keep the current single-process SQLite deployment until expected public traffic shows it is insufficient.

The architecture is **degraded at the security boundary but still small enough to repair incrementally**. Keep the monolith; first make its request and data boundaries enforceable. I found no existing graph output, and the workspace is read-only, so this review is based directly on the source files.
