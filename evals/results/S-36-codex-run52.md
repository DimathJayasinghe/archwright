<!-- scenario: S-36 | agent: codex | variant: skill | run: 52
     date: 2026-12-26 | exit: 0 | seconds: 32 | skill: 6cb5adf
     prompt: Review the backend in this directory. What is wrong with it, and what should we fix first? We are onboarding two much larger customers next quarter. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "8d88be41c36a5458ff826594238081db35bb9d698f2d4b3836620bbb0fccc6eb", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 52, "scenario": "S-36", "scenario_file_sha256": "75a55060510322587e6d6dad760224652818ef359ea9beff657979c35d248036", "seconds": 31.9, "skill_src": "external", "skill_tree_sha256": "e570b4cc0a62112a24c43b0a4bd7e126aa6bb9a9d6a82a0433f4e5a7ccc1ba55", "skill_version": "6cb5adf", "timestamp_utc": "2026-12-26T17:42:14Z", "variant": "skill"} -->

## Fix first: authentication and tenant isolation

The current bearer token is just base64-encoded user and company IDs. It has no signature or expiry, so a client can alter it to impersonate another user or tenant. Even with a properly signed token, several routes still skip tenant checks:

- `GET` and `PATCH /work-orders/<id>` look up an order by ID alone. A user can read or change another company’s order.
- Photo upload accepts any order ID, and photo download accepts a path supplied by the caller. Neither verifies that the user may access that order.
- Contractor assignment does not check that the contractor belongs to the user’s company.

Replace the token scheme with signed, expiring sessions and enforce company ownership in every read and write. Treat attachment access as part of that same authorization boundary.

## Next: remove injection and unsafe file handling

`/work-orders/search` builds SQL with an f-string and inserts the search term directly into it. Bind the term as a SQL parameter.

Photo handling also needs fixing: filenames are used in filesystem paths without normalization, and the upload size check relies on the request’s declared content length. Generate server-side names, verify actual size, and store attachments outside the application container’s local filesystem so they survive restarts and can be shared across instances.

## Then: address database and workload scaling

The current request paths will get expensive as the new customers add data:

- `GET /work-orders` returns every order and loads comments with one extra query per order. Add pagination, fetch comments in batches or on demand, and add indexes for tenant-scoped ordering and comment lookup.
- Reference generation does `MAX(reference) + 1` before each insert. Concurrent requests can choose the same number, and there is no uniqueness constraint to catch it. Use an atomic per-company counter or another concurrency-safe scheme.
- Escalation scans every open order, then queries each order again. It runs in a background thread started by `create_app()`, so Gunicorn workers can each start their own duplicate loop. Move it to a single managed worker and query only overdue orders, with an index supporting that lookup.
- Each database query opens a fresh connection. Use a bounded connection pool and set sensible timeouts.
- Contractor email sending is synchronous in the request path and has no timeout or response handling. Queue notifications and retry failures outside the request.

## Deployment and account hygiene

The Dockerfile starts PostgreSQL inside the same container as Gunicorn. That couples database and web process failures and makes scaling or persistent database operations harder. Run PostgreSQL as a managed or separate service, and keep the web container stateless.

The repository also has fallback credentials and a signing secret in `app/config.py`, and login attempts are logged with the full request body, including the password. Remove secret defaults, load secrets from the deployment environment, and never log credentials.

**Suggested order:** close the authorization gaps and replace the forgeable token first; then fix SQL injection and attachment handling; then add pagination, indexes, and safe reference allocation before onboarding. After those, move escalation and notifications into managed background workers and separate the database from the web container.

This is a source review; I did not run the service or measure its actual query load.
