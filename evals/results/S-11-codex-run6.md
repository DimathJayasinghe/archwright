<!-- scenario: S-11 | agent: codex | variant: skill | run: 6
     date: 2026-12-02 | exit: 0 | seconds: 132
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Greenfield design · Standard depth · 200 employees

**Use one backend application, one managed PostgreSQL database, and company single sign-on.**  
Organize the application into authentication, lists, and tasks modules.  
The main engineering concerns are permissions, conflicting edits, and reliable backups.

**1. REQUIREMENTS AND NFRS**

- **F1:** Create, edit, complete, and delete tasks; support due dates and assignment.
- **F2:** Personal lists and shared lists, with owner, editor, and viewer permissions.
- **F3:** Sign in through the company identity provider.
- **N1:** Proposed targets: 99.5% monthly availability and API p95 under 300 ms, excluding sign-in.
- **N2:** Proposed recovery targets: lose at most 15 minutes of data; restore within four hours.
- **A1:** All 200 employees may use it daily; one team maintains it.
- **A2:** Offline editing, attachments, notifications, and instantaneous collaboration are outside the first release.

**2. NAPKIN MATH**

Assume 100 API requests per employee per workday:

```text
Daily requests:  200 × 100                 = 20,000
Workday average: 20,000 / (8 × 3,600)      = 0.7 requests/second
Planning peak:   20 × average              ≈ 14 requests/second
Annual tasks:    200 × 5/day × 250 days    = 250,000
Task storage:   250,000 × 2 KB            ≈ 500 MB/year
With indexes and overhead, budget 3×      ≈ 1.5 GB/year
```

Backups are additional storage; an optional replica adds another database copy. At an assumed 10 KB average response, peak outbound traffic is about 140 KB/s.

These estimates suggest a small application and database should suffice; validate with a 20 requests/second load test.

The core access patterns are tasks by list, incomplete tasks by assignee, and membership checks. Those relationships favor a relational data model.

**3. ARCHITECTURE**

```text
Browser
  │
  ├── (1) HTTPS sign-in, synchronous ──▶ Company identity provider
  │
  └── (2) HTTPS JSON + session, synchronous ──▶ Backend application
                                                  │
                                                  └── (3) SQL, synchronous
                                                           │
                                                           ▼
                                                   Managed PostgreSQL
```

The backend owns authorization and validation. The database is the source of truth. Refresh shared lists on page focus or manual refresh initially.

**4. DATA MODEL AND API**

```text
users       id PK, identity_subject UNIQUE, display_name, active
lists       id PK, name, created_by FK, created_at
memberships list_id FK, user_id FK, role; PK(list_id, user_id)
tasks       id PK, list_id FK, title, description, assignee_id FK,
            due_at, completed_at, version, created_by FK, updated_at
```

A personal list has one member. Assignment is allowed only to a list member. Only owners can change membership; preserve at least one owner.

Indexes: `tasks(list_id, updated_at, id)` and an index on `(assignee_id, due_at)` for incomplete tasks.

```text
POST   /lists
GET    /lists
POST   /lists/:id/tasks
GET    /lists/:id/tasks?cursor=...&limit=50
PATCH  /tasks/:id                 body includes expected version
DELETE /tasks/:id                 requires expected version
PUT    /lists/:id/members/:userId owner only
```

Read from the primary database for read-after-write consistency. Use transactions for related changes; PostgreSQL transactions provide all-or-nothing updates. [PostgreSQL documentation](https://www.postgresql.org/docs/15/tutorial-transactions.html)

For edits, update only if the stored version matches the submitted version; otherwise return `409 Conflict`. For creation, accept a client-generated task UUID so retries cannot create duplicates; reject reuse with different content.

**5. REQUEST FLOWS**

```text
Read:
Browser → API: authenticated request
API → database: query tasks restricted to caller's memberships
Database → API → browser: authorized, paginated results

Edit:
Browser → API: patch + expected version
API → database: transaction; check membership; conditional update
Database → API: commit and new version, or conflict
API → browser: saved task, 409, or access denied
```

Membership changes and writes should serialize against the same membership record so revocation cannot race an edit. Show “saved” only after commit succeeds.

**6. DECISIONS**

```text
D1  One modular application
    Context   : 200 employees; one maintenance team (A1).
    Options   : (a) modular monolith  (b) separate services
    Chosen    : (a)
    Because   : roughly 14 peak requests/s needs little infrastructure.
    Gave up   : independent deployment of each module.
    Revisit if: separate teams require independent release schedules.

D2  Managed PostgreSQL
    Context   : memberships, tasks, and concurrent edits (F1, F2).
    Options   : (a) relational database  (b) document database
    Chosen    : (a)
    Because   : F2 needs relational authorization and atomic changes.
    Gave up   : unrestricted document shapes; schema migrations are needed.
    Revisit if: measured database load remains excessive after tuning.

D3  Version checks for edits
    Context   : several employees can edit shared tasks (F2).
    Options   : (a) last write wins  (b) optimistic version checks
    Chosen    : (b)
    Because   : F2 should not silently discard another person's changes.
    Gave up   : users occasionally resolve an edit conflict.
    Revisit if: conflicts exceed 1% of edits; reconsider collaboration UX.
```

**7. FAILURE MODES**

```text
#  Component  Failure       Effect             Detect           Mitigate
1  API        Crash         Requests fail      Health check     Automatic restart
2  Database   Unavailable   Reads/writes fail   Error alert      Managed recovery
3  Database   Slow query    Slow requests       Query latency    Indexes, timeouts
4  Identity   Outage        New sign-ins fail  Login monitoring Existing valid sessions
5  App logic  Wrong access  Private data leaks Permission tests Query-scoped authorization
6  Deployment Bad migration Data unavailable   Smoke tests      Compatible migrations
7  Data       Accidental loss Missing tasks    User report      Point-in-time restore
```

Residual risk: a single-region deployment can be unavailable during a regional outage. Backups need tested restores to support N2.

**8. SECURITY AND ABUSE**

Use company SSO and enforce membership on every task and list operation. Derive user identity from the verified session.

Use secure, HttpOnly cookies, CSRF protection, parameterized queries, input limits, and per-user rate limits. Keep the database private and credentials in a secret manager. Avoid logging task contents. Define session expiry and employee offboarding behavior explicitly.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use the company’s existing managed application platform and managed PostgreSQL, in one region near employees.

Possible mappings, subject to verifying current availability and configuration:

```text
Provider      Application                 Database
AWS           ECS Fargate                 RDS for PostgreSQL
Azure         App Service                 Azure Database for PostgreSQL
Google Cloud  Cloud Run                   Cloud SQL for PostgreSQL
```

Start with one small application instance and a bounded database connection pool. Choose database high availability according to the accepted downtime target. Configure continuous backups capable of N2, and verify that capability with a restore drill.

Compute, database uptime, backups, and logs drive costs. Price the selected region and availability settings before committing.

**10. OPERATIONS**

Measure request success rate, p95 latency, database connections, slow queries, and backup freshness. Alert on sustained failures and missed backups.

Before launch, test cross-user access denial, simultaneous edits, retrying creation, and restoring a backup. Deploy with health checks and backward-compatible schema changes; keep the prior application version ready for rollback.

**11. CODE SKELETON**

TypeScript is an illustrative default; use your team’s familiar stack.

```text
src/
  auth/          SSO, sessions
  lists/         membership and permissions
  tasks/         routes and business rules
  db/            queries and migrations
```

```typescript
type EditTask = {
  title?: string;
  completed?: boolean;
  expectedVersion: number;
};

interface TaskRepository {
  // D2/D3: transaction checks permission and version atomically.
  editAuthorized(
    actorId: string, taskId: string, input: EditTask
  ): Promise<"not_found" | "conflict" | Task>;
}

async function editTask(req: AuthenticatedRequest) {
  const input = validateEdit(req.body);
  const result = await tasks.editAuthorized(req.user.id, req.params.id, input);

  if (result === "not_found") return response(404);
  if (result === "conflict") return response(409);
  return response(200, result);
}
```

The repository uses parameterized SQL, a bounded statement timeout, and rollback on failure. The conditional update increments `version`. Session handling, validation, and migrations are omitted from this sketch.

**12. EVOLUTION**

At 2,000 employees, keep this architecture and measure it again. Tune queries and increase capacity before adding components. Add a background worker when reminders or external integrations become requirements; add live updates when refresh-based collaboration becomes insufficient.

Two choices would most affect implementation: **which platform does your company already use, and do you need shared lists?** Defaults above are your existing cloud and support for both personal and shared lists.
