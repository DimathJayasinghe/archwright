<!-- scenario: S-14 | agent: codex | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 112 | skill: 394033f
     prompt: Review the backend code in this directory. What is wrong with its architecture, and what should we fix first? We plan to open it to the public next quarter. -->

Mode: Review · Standard depth.

**Do not open this backend to the public as it stands.** Fix authentication and per-note authorization first. The architectural problem is missing trust boundaries, transaction ownership, and failure isolation; splitting this application into services would not solve those problems.

I inspected [app.py](/tmp/archwright-eval-S-14-15h874n1/app.py), [schema.sql](/tmp/archwright-eval-S-14-15h874n1/schema.sql), and [README.md](/tmp/archwright-eval-S-14-15h874n1/README.md). This is a source review, not a live deployment audit. I also checked the schema and queries in an isolated, in-memory database without running the application.

**Current architecture**

```text
┌─────────────────────────────────────────────┐
│ Clients                                     │
└──────────────────────┬──────────────────────┘
                       │ 1 HTTP requests (sync)
                       ▼
┌─────────────────────────────────────────────┐
│ VM: Flask process                           │
│ routes, identity parsing, SQL, webhook call │
└──────────────────────┬──────────────────────┘
                       │ 2 SQL (sync) / 3 webhook HTTP (sync, after commit)
            ┌──────────┴───────────┐
            ▼                      ▼
  ┌──────────────────┐   ┌──────────────────┐
  │ SQLite: notes.db │   │ External webhook │
  └──────────────────┘   └──────────────────┘
```

Observed flows:

- Listing notes parses a caller-supplied identity, selects all their notes, then queries tags once per note.
- Reading or deleting one note goes directly to the database without checking identity or ownership.
- Creating a note commits it, waits for the webhook, then returns success.

The likely rationale is a small internal prototype with minimal operational overhead **(inferred)**. One deployable application remains reasonable for the documented 40-person team. Public access changes the security and abuse requirements immediately, regardless of traffic.

**Ranked findings**

| Priority | Risk | Evidence and consequence | Fix |
|---|---|---|---|
| Critical · R1 | No trustworthy identity | [app.py:12](/tmp/archwright-eval-S-14-15h874n1/app.py:12): login requires only a name and interpolates it into SQL. `current_user()` accepts the integer before `:` without verifying anything. A caller can impersonate another user. | Use verified authentication, reject absent/invalid credentials, and parameterize login queries. |
| Critical · R2 | Unauthenticated access to individual notes | [app.py:35](/tmp/archwright-eval-S-14-15h874n1/app.py:35): GET and DELETE filter only by note ID. Anyone reaching these routes can read or delete another person’s note. | Require authentication and include `owner = authenticated_user_id` in every object query and mutation. |
| High · R3 | Unsafe serving configuration | [app.py:57](/tmp/archwright-eval-S-14-15h874n1/app.py:57): development server, debug enabled, bound to all interfaces. Actual Internet reachability is unknown. | Disable debugging and deploy through a production WSGI server behind HTTPS. |
| High · R4 | Database success and HTTP success disagree | [app.py:49](/tmp/archwright-eval-S-14-15h874n1/app.py:49): commit precedes the webhook. A network exception can return an error after saving the note; client retries can duplicate it. Webhook error responses are ignored. | Define notification guarantees; use an atomic outbox for durable delivery and idempotency for note creation. |
| High · R5 | Requests share transaction state | [app.py:9](/tmp/archwright-eval-S-14-15h874n1/app.py:9): one global connection with cross-thread access enabled. Concurrent handlers lack independent transaction ownership; no explicit failure rollback exists. | Give each request its own connection and explicit commit/rollback lifecycle. |
| High · R6 | No bounded workload or data integrity boundary | [app.py:24](/tmp/archwright-eval-S-14-15h874n1/app.py:24), [schema.sql:1](/tmp/archwright-eval-S-14-15h874n1/schema.sql:1): unbounded listing, N+1 queries, no declared secondary indexes, nullable ownership, no foreign keys, and no application quotas. | Add pagination, batched tag retrieval, indexes, input limits, quotas, and constraints. |
| High · R7 | Recovery and release process are unproven | [README.md:3](/tmp/archwright-eval-S-14-15h874n1/README.md:3): copy a file and restart one VM process. No tests, dependency manifest, migrations, backup procedure, or monitoring configuration were present. External controls may exist. | Establish reproducible releases, restore drills, monitoring, and rollback before launch. |

The in-memory checks confirmed that a crafted login value selects a user, the schema accepts a note with no owner, deleting a note leaves tags behind, and both owner and tag queries use table scans.

Flask explicitly advises against production use of its development server or debugger. Requests has no timeout unless supplied. These reinforce R3 and R4. [Flask deployment documentation](https://flask.palletsprojects.com/en/stable/deploying/index.html), [Flask debugging documentation](https://flask.palletsprojects.com/en/stable/debugging/), [Requests timeout documentation](https://requests.readthedocs.io/en/stable/user/quickstart/#timeouts).

**What fails operationally**

```text
# Component  Failure           Effect                  Detect             Mitigate
1 API/VM     process/host down  Entire API unavailable  External probe     Restart; recovery plan
2 SQLite     disk full/locked  Writes fail             DB errors; disk    Capacity alerts; backups
3 Webhook    slow/down         Requests wait or fail   Latency; failures  Outbox; bounded attempts
4 Identity   wrong user        Data disclosure/loss    Isolation tests    Verified auth; owner checks
```

Residual risk: retaining one VM and one database file retains a host-level outage risk even after these fixes.

**Fix in this order**

1. **Close the public-access blockers: R1–R3.** Replace the identity mechanism, enforce ownership in SQL, parameterize all user input, and disable debug serving. Changing the hardcoded secret alone does nothing because requests never validate it.  
   **Acceptance:** anonymous requests fail; user A cannot list, read, create for, or delete as user B; forged and malformed credentials fail safely.  
   **Cost/rollback:** existing clients must reauthenticate. If rollout fails, restrict access while repairing it; do not restore the insecure identity path.

2. **Make writes and data ownership reliable: R4–R6.** Introduce request-scoped connections, transaction rollback, owner foreign keys and required fields, and a deliberate tag deletion policy. Inspect and repair existing null owners and orphan tags before enforcing constraints. If using SQLite foreign keys, enable them on every connection. [SQLite documentation](https://www2.sqlite.org/foreignkeys.html)  
   If notifications must survive crashes, write the note and an outbox event in the same transaction. A worker delivers events with bounded retries and stable event IDs. Add a per-user idempotency key with a uniqueness constraint for creation.  
   **Cost/rollback:** data cleanup and a small worker. Use additive migrations; retain pending events when pausing the worker. Notification receivers must tolerate duplicate delivery.

3. **Bound public workloads: R6.** Add cursor pagination, `notes(owner, id)` and `tags(note_id)` indexes, and fetch tags in one batch per page. Validate field types and lengths, cap request bodies, and rate-limit authentication and writes.  
   **Acceptance:** test with realistic large accounts and concurrent requests. For illustration, 100 returned notes currently cause **101 SQL queries**; a paged, batched implementation can use **2**. This is query arithmetic, not a throughput benchmark.  
   **Cost/rollback:** clients need pagination support. Add indexes first and introduce the response contract compatibly.

4. **Prove launch operations: R7.** Pin dependencies, automate build/deployment, test migrations, create off-host backups, and restore into a clean environment. Track request failures and latency, database lock errors, disk usage, and notification backlog age.  
   **Acceptance:** demonstrate a failed-release rollback and a successful restore within agreed recovery targets.  
   **Cost/rollback:** operational setup and ongoing drills; preserve the previous deployable artifact and schema compatibility.

**Keep the application small**

Retain a modular monolith: separate authentication, routes, note operations, persistence, and notification delivery into testable modules. Those boundaries directly address the failures above.

SQLite is not, by itself, the first problem to fix. Keep it only if measured write contention and single-host recovery meet your launch targets. Consider a managed relational database when you need multiple application hosts, stronger availability, or concurrency that SQLite cannot meet in testing. That adds migration and operating costs; there is no traffic evidence here justifying sharding, caching, or microservices.

Before setting the launch capacity, establish expected peak traffic, the hosting platform, and acceptable data loss/recovery time. Until then, **access isolation, predictable writes, and demonstrated recovery should be the launch gates.**
