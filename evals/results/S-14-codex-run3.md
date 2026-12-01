<!-- scenario: S-14 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 2000
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->

Review mode · standard depth.

**This backend should not be exposed publicly in its current state.** The first fixes are authentication, ownership checks, and SQL injection.
The single-service architecture is reasonable; the missing trust boundaries and failure handling are the problem.
Keep the application small and fix these issues incrementally before changing databases or introducing services.

I inspected [app.py](/tmp/archwright-eval-S-14-tzee8_nt/app.py), [schema.sql](/tmp/archwright-eval-S-14-tzee8_nt/schema.sql), and [README.md](/tmp/archwright-eval-S-14-tzee8_nt/README.md). This is a static review; the application labels itself a test fixture. No deployment configuration, tests, dependency manifest, or backup procedure was present, so infrastructure controls outside this directory remain unverified.

The documented architecture is one process on one VM with a local SQLite file:

```text
┌──────────────────────────────┐
│ Client                       │
└──────────────────────────────┘
              │ 1 HTTP requests (sync)
              ▼
       Untrusted input boundary
┌──────────────────────────────┐
│ Flask application / VM       │
└──────────────────────────────┘
              │ 2 SQL reads and writes (sync)
              ▼
┌──────────────────────────────┐
│ Local SQLite file            │
└──────────────────────────────┘

Flask ── 3 HTTP notification after commit (sync) ──▶ External webhook
```

Requests currently follow three important paths:

- Login interpolates a supplied name into SQL, then returns a token containing a user ID and a static secret.
- Listing notes trusts the user ID supplied in the authorization header; individual reads and deletes bypass even that mechanism.
- Creating a note commits the database transaction, then waits for an external webhook before responding.

The design likely started as an internal prototype—an inference consistent with the README’s roughly 40 users. One process and one database simplify deployment, but internal usage has hidden defects that become immediate public-access risks.

**Ranked findings**

| Priority | Finding | Consequence |
|---|---|---|
| P0 · R1 | Authentication trusts client-supplied identity | Anyone can impersonate another user |
| P0 · R2 | Individual note reads/deletes lack authorization | Anonymous users can read or delete others’ notes |
| P0 · R3 | Login builds SQL from raw input | An attacker can change the login query |
| P1 · R4 | Database commit and webhook delivery are disconnected | Failed responses can conceal successful writes; notifications can disappear |
| P1 · R5 | Shared database connection and weak schema | Request transactions lack isolation in application code; invalid relationships are permitted |
| P1 · R6 | Unsafe launch defaults and unverified recovery | Public errors, abuse, outages, and data loss lack demonstrated controls |
| P2 · R7 | Unbounded listing and repeated tag queries | Work per request grows with a user’s entire dataset |

1. **Authentication is effectively absent.**  
   [app.py:19](/tmp/archwright-eval-S-14-tzee8_nt/app.py:19) extracts an integer from the header without verifying any secret, signature, session, or expiry. A header containing another user’s numeric ID is sufficient to select their identity. Login also requires only a name, and returns the static secret as part of its token. Changing that secret alone does not fix this.

   Use a maintained authentication implementation, validate credentials or an external identity assertion, and resolve identity from a verified session/token. Reject missing or malformed credentials consistently. Require authentication for creation; currently a missing header permits an ownerless note.

2. **Object ownership is never checked on individual notes.**  
   [app.py:35](/tmp/archwright-eval-S-14-tzee8_nt/app.py:35) reads and deletes by note ID alone. Neither operation calls `current_user()`.

   Require verified identity and constrain both queries by `id` **and** `owner`. Centralize this access rule so future handlers cannot accidentally omit it. Add tests proving anonymous users and user B cannot read or delete user A’s notes. Randomizing IDs would not repair the authorization defect.

3. **Login is vulnerable to SQL injection.**  
   [app.py:15](/tmp/archwright-eval-S-14-tzee8_nt/app.py:15) embeds the supplied name directly into SQL.

   Parameterize this query immediately. Validate request structure, types, and lengths at every endpoint; missing fields and malformed authorization currently also produce uncontrolled errors.

4. **Creation has an ambiguous success boundary.**  
   [app.py:49](/tmp/archwright-eval-S-14-tzee8_nt/app.py:49) commits the note before making a webhook call without an explicit timeout or response-status check. A network exception can produce an error response after the note exists; retrying creation can duplicate it. An HTTP error from the webhook is ignored.

   Decide whether notification delivery is required. If required, write the note and an outbox event in one transaction, then deliver events from a worker with bounded retries and delivery IDs. The receiver must tolerate duplicate delivery. Add request idempotency for retried creation. If notifications are best-effort, explicitly record failures and bound their effect on request latency.

5. **Database ownership and integrity need tightening.**  
   [app.py:9](/tmp/archwright-eval-S-14-tzee8_nt/app.py:9) shares one connection across requests and disables its thread-affinity check. That does not establish independent request transactions; concurrent handlers can interfere through shared transaction state.

   Use request-scoped connections with explicit commit, rollback, and cleanup. [schema.sql:1](/tmp/archwright-eval-S-14-tzee8_nt/schema.sql:1) also permits null owners, nonexistent references, and orphan tags. Add appropriate `NOT NULL` and foreign-key constraints, enable SQLite foreign-key enforcement, define tag deletion behavior, and index `notes(owner, id)` and `tags(note_id)`. Audit existing data before applying constraints.

6. **The documented deployment is unsuitable for launch.**  
   [app.py:56](/tmp/archwright-eval-S-14-tzee8_nt/app.py:56) starts Flask with debug mode on all interfaces, and the README instructs operators to use that entry point.

   Disable debug mode, use a production server behind TLS, add request-size limits and rate limits, and establish reproducible dependencies and releases. Verify backups by restoring them. Copying a file and restarting is not a demonstrated rollback or recovery process.

7. **Listing has predictable amplification.**  
   [app.py:27](/tmp/archwright-eval-S-14-tzee8_nt/app.py:27) loads all notes and performs one additional query per note. For **N notes, that is 1 + N queries**; a hypothetical 1,000-note account triggers 1,001 queries for one request.

   Add bounded cursor pagination and batch tag retrieval. With an illustrative 50-note page, this can become two bounded queries. Traffic forecasts are unknown, so there is no evidence yet that database replacement is the first performance fix.

**What to fix first**

1. **Close R1–R3 together, immediately.** Introduce verified authentication, enforce ownership on every operation, and parameterize login. Acceptance: anonymous, forged-identity, cross-user, and injection tests fail safely. This changes the client login contract; retire old tokens. Rollback must preserve restricted access, never restore the bypasses.

2. **Make writes and data integrity reliable.** Address R4–R5 with transaction boundaries, constraints, and an explicit notification-delivery contract. The cost is data cleanup, migrations, and potentially one worker. Use additive migrations first; retain pending outbox events if delivery is paused.

3. **Make deployment recoverable and abuse-resistant.** Address R6 before inviting public users. Require a staging rollout, a tested restore, a previous-version rollback, and monitoring for errors, latency, database locks, disk usage, and failed notifications. Set recovery targets and an incident owner.

4. **Bound work, then measure capacity.** Address R7 and load-test representative account sizes, concurrent writes, slow webhooks, and restart scenarios. Move to a server database when measured write contention, recovery requirements, or multiple application replicas justify it.

Retain one deployable application, with clear authentication, note-access, persistence, and notification boundaries. **The public-launch gate should be demonstrated isolation between users, reliable writes, and recoverable operation.** A microservices rewrite would leave the highest-risk defects unresolved.
