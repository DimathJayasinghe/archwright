<!-- scenario: S-11 | agent: codex | variant: skill | run: 7
     date: 2026-12-02 | exit: 0 | seconds: 93 | skill: eaacba1
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Mode: greenfield design; standard depth.

**Use one backend application, a managed PostgreSQL database, and your company’s existing login system.**  
For 200 users, permissions and reliable saves matter more than distributed infrastructure.  
Deploy on the platform your company already operates.

**1. REQUIREMENTS AND NFRS**

Proposed scope and targets, assuming a small internal web app:

- **F1:** Create, edit, complete, delete, and filter tasks by status and due date.
- **F2:** Personal lists plus shared lists, with owner, editor, and viewer permissions.
- **N1:** Normal API requests complete within 300 ms at p95.
- **N2:** Target 99.5% monthly availability; recovery within four hours and at most one hour of data loss after a disaster.
- **N3:** Users can access only lists they belong to.

Assumptions: **A1:** 200 daily users, each making 100 API requests per workday. **A2:** Five new tasks per user per workday. **A3:** One small development team, one region, and company SSO available.

Attachments, reminders, offline synchronization, and instant collaborative editing are outside the initial scope.

**2. NAPKIN MATH**

```text
Traffic: 200 users × 100 requests = 20,000 requests/workday
         20,000 / 28,800 working seconds ≈ 0.7 requests/s
         Assume a 10× burst ≈ 7 requests/s; validate at 20 requests/s.

Storage: 200 × 5 tasks × 250 workdays = 250,000 tasks/year
         At an assumed 2 KB/task = 500 MB/year raw.
         Allow 3× for indexes and overhead ≈ 1.5 GB/year,
         excluding backups and transaction logs.

Network: 7 requests/s × assumed 20 KB response ≈ 140 KB/s.
```

These estimates support one small application deployment and one database. Benchmark the actual queries before choosing instance sizes.

**3. ARCHITECTURE**

```text
Browser ── 1 HTTPS requests, synchronous ──▶ Backend application
                                                │
                                                ├── 2 OIDC login exchange, sync
                                                │       └──▶ Company identity provider
                                                │
                                                └── 3 SQL reads/writes, sync
                                                        └──▶ PostgreSQL
```

Keep authentication, lists, and tasks as modules in the same application. Serve the frontend and API under one origin. Refetch on navigation and after edits; shared lists can poll every 30 seconds while visible.

**4. DATA MODEL AND API**

```text
users
  id PK, identity_issuer, identity_subject, display_name, disabled_at
  UNIQUE(identity_issuer, identity_subject)

lists
  id PK, name, created_at

list_members
  list_id FK, user_id FK, role: owner|editor|viewer
  PRIMARY KEY(list_id, user_id)

tasks
  id UUID PK, list_id FK, title, description, status, due_date,
  created_by FK, version, created_at, updated_at, deleted_at

sessions
  token_hash PK, user_id FK, expires_at
```

A personal list has one member. An owner controls membership; editors modify tasks; viewers read. Prevent removal of the last owner in a transaction.

Index membership by `user_id`, and active tasks by `(list_id, status, due_date, id)`. Paginate results, initially capped at 100 tasks.

```text
GET    /lists
POST   /lists
GET    /lists/{id}/tasks?status=open&cursor=...
POST   /lists/{id}/tasks
PATCH  /tasks/{id}              body includes expected version
DELETE /tasks/{id}              requires expected version
PUT    /lists/{id}/members/{userId}
DELETE /lists/{id}/members/{userId}
```

Read and write against the primary database for immediate read-after-write behavior. Return `409` on conflicting edits, `404` for inaccessible objects, and `429` for throttling.

For creation retries, accept a client-generated task UUID. A repeat request must return the existing authorized task or a conflict, never overwrite it.

**5. REQUEST FLOWS**

```text
Read:
Browser ──▶ API: authenticate session
API     ──▶ Database: fetch tasks restricted by list membership
Browser ◀── API: authorized, paginated results

Edit:
Browser ──▶ API: task patch + expected version
API     ──▶ Database: transaction; authorize; conditional update
Database ──▶ API: committed task, or version conflict
Browser ◀── API: updated task, or 409 requiring refresh
```

Use `UPDATE ... WHERE version = expected_version`, incrementing the version on success. This prevents two users silently overwriting each other. PostgreSQL rechecks an update’s condition after a concurrent update under Read Committed isolation. [PostgreSQL documentation](https://www.postgresql.org/docs/current/transaction-iso.html)

**6. DECISIONS**

```text
D1  Application structure
    Context   : A1, A3: small workload and team
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : about 7 peak requests/s does not require independent scaling
    Gave up   : independent deployment of individual modules
    Revisit if: multiple teams need independent release schedules

D2  Storage
    Context   : F2, N3 require membership checks and consistent updates
    Options   : (a) PostgreSQL  (b) document database
    Chosen    : (a)
    Because   : tasks, lists, and membership form a small relational model
    Gave up   : schema-free document changes
    Revisit if: measured query or storage limits remain after indexing and sizing

D3  Client updates
    Context   : instant collaboration is outside initial scope
    Options   : (a) refetch/poll  (b) WebSockets
    Chosen    : (a)
    Because   : even 200 visible clients polling every 30 s add only 6.7 reads/s
    Gave up   : immediate visibility of colleagues' edits
    Revisit if: shared updates must appear in under two seconds
```

**7. FAILURE MODES**

```text
#   Component  Failure          Effect           Detect          Mitigate
R1  App        Crash/deploy     Requests fail    Health checks   Restart; rollback
R2  Database   Down             Reads/writes fail Availability    Restore/failover
R3  Database   Slow query      High latency     Query metrics   Indexes; timeouts
R4  App        Wrong overwrite Lost edits       Conflict tests  Version checks
R5  Identity   Provider down   New login fails  Login metrics   Existing sessions expire normally
R6  Data       Accidental loss Tasks missing    User reports    Soft delete; backups
```

Retain soft-deleted tasks for an assumed 30 days. Enable point-in-time recovery and test restoration. A regional outage still causes downtime; recovery targets require a measured restore drill.

**8. SECURITY AND ABUSE**

Use company OIDC login, restricting access to the intended organization and assigned users. Store sessions in secure, HttpOnly cookies; protect state-changing requests against CSRF.

Check membership on every object operation. Use parameterized SQL, input length limits, and modest per-user rate limits. Keep the database private, credentials in managed secrets, and task contents out of application logs. Define how employee offboarding revokes active sessions.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use a managed application host and managed database in one region. Start with one application instance if brief restarts are acceptable; add a second when deployment availability requires it.

Candidate mappings, subject to verifying regional availability, pricing, and backup capabilities:

```text
Provider       Application                 Database
AWS            ECS Fargate                 RDS PostgreSQL
Azure          App Service                 Azure Database for PostgreSQL
Google Cloud   Cloud Run                   Cloud SQL for PostgreSQL
```

Database baseline capacity, backups, application uptime, and networking will dominate costs. Use the existing company platform to avoid adding another operational environment.

**10. OPERATIONS**

Monitor request success, p95 latency, database connections, slow queries, and backup freshness. Alert on sustained failures and missed backups.

Use automated deployments, backward-compatible schema migrations, and a documented rollback procedure. Before launch, test cross-user access, concurrent edits, duplicate creation retries, and backup restoration.

**11. CODE SKELETON**

Illustrative TypeScript organization:

```text
src/auth/       SSO, sessions
src/lists/      membership and permissions
src/tasks/      routes, validation, task operations
src/db/         queries and migrations
```

```typescript
type EditTask = {
  title?: string;
  status?: "open" | "done";
  expectedVersion: number;
};

interface TaskRepository {
  // Transaction: authorize, update if version matches, commit. D2
  editAuthorized(
    userId: string, taskId: string, patch: EditTask
  ): Promise<"not_found" | "conflict" | Task>;
}

async function editTask(req: Request) {
  const user = await requireSession(req);
  const patch = validateEdit(req.body);
  return mapResult(await tasks.editAuthorized(user.id, req.params.id, patch));
}
```

`Task`, framework adapters, and validation implementations are omitted. Apply database statement deadlines and avoid blindly retrying mutations.

**12. EVOLUTION**

At 2,000 users, retain this architecture initially: measure, tune queries, and increase application/database capacity as needed. Add background jobs when reminders or integrations introduce slow work. Add push updates when collaboration requirements demand them.

The three choices to confirm are whether lists need sharing, which company platform will host the app, and whether the proposed recovery targets are sufficient. The defaults above provide a workable starting design.
