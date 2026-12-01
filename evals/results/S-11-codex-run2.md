<!-- scenario: S-11 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 616
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Mode: Greenfield design. Standard depth, small internal application.

**Use one backend application, managed PostgreSQL, and your company’s existing sign-in.**  
Keep authentication, lists, and tasks as modules in one deployable application.  
Prioritize permissions, safe concurrent edits, and tested backups.

**Requirements and assumptions**

- **F1:** Create, edit, complete, delete, and filter tasks by list, assignee, and due date.
- **F2:** Personal and shared lists, with owner, editor, and viewer permissions.
- **F3:** Company sign-in; disabled employees lose access.
- **N1:** Proposed targets: ordinary API requests below 300 ms at p95; 99.5% monthly availability.
- **N2:** Proposed recovery targets: lose at most 15 minutes of data and restore within four hours.
- **A1:** 200 users, one small development team, one geographic region.
- **A2:** Each user generates 100 API requests and creates five tasks per working day.
- **A3:** Other people’s changes can appear on refresh or within 30 seconds.

Offline editing, attachments, recurring tasks, and notifications are outside the initial scope.

**Capacity**

```text
Requests: 200 × 100 = 20,000/day
          Across an 8-hour workday: about 0.7 requests/second
          Assume 10× bursts: about 7 requests/second

Tasks:    200 × 5 = 1,000 new tasks/day
Storage:  1,000 × 365 × 3 years × 2 KB = about 2.2 GB
          Conservative: assumes creation on weekends too.
          Allow additional space for indexes, backups, and database overhead.

Polling:  200 active browsers / 30 seconds = 6.7 extra requests/second
Payload:  Assume 10 KB/response; 20 requests/second ≈ 200 KB/second
```

Start by load-testing **20 requests/second**. This is a modest workload; database queries and connection limits deserve attention before adding infrastructure.

**Data and architecture**

The core relationships are users → list memberships → lists → tasks. Reads fetch authorized lists, tasks within a list, and tasks assigned to the current user. Writes change one task or membership transactionally.

```text
┌──────────────────────────────┐
│ Employee browser             │
└──────────────────────────────┘
       │ 1. HTTPS requests (sync)
       ▼
┌──────────────────────────────┐
│ Backend application          │
│ Auth, lists, tasks            │
└──────────────────────────────┘
       │ 2. SQL transactions (sync)
       ▼
┌──────────────────────────────┐
│ Managed PostgreSQL           │
│ Data, sessions, memberships   │
└──────────────────────────────┘

Browser + backend ↔ Company identity provider
3. Sign-in redirects and token exchange (sync)
```

Serve the frontend and API under the same origin to simplify browser authentication.

```text
users        id PK, identity_issuer, identity_subject, display_name, active
             UNIQUE(identity_issuer, identity_subject)

lists        id PK, name, created_by FK, created_at

list_members list_id FK, user_id FK, role
             PRIMARY KEY(list_id, user_id)

tasks        id PK, list_id FK, title, description, status,
             assignee_id FK nullable, due_at nullable,
             version, created_by FK, created_at, updated_at
```

A personal list has one member. Add indexes on memberships by user, tasks by `(list_id, status, id)`, and tasks by `(assignee_id, status, due_at)`. Validate that assignees belong to the list.

```text
GET    /lists
POST   /lists
GET    /lists/{id}/tasks?status=open&cursor=...
POST   /lists/{id}/tasks
PATCH  /tasks/{id}             includes expected version
DELETE /tasks/{id}             includes expected version
PUT    /lists/{id}/members/{userId}
DELETE /lists/{id}/members/{userId}
```

Paginate results. Read from the primary database so a successful edit is visible immediately on subsequent reads.

**Request flows**

```text
Read:
Browser → authenticate → check membership → query tasks → return page

Update:
Browser → authenticate → validate → transaction:
  check permission → update WHERE version = expected → increment version
→ commit → return updated task
```

If someone else edited the task first, return `409 Conflict` and let the user reload before retrying. PostgreSQL supports the transactional behavior needed for this conditional-update approach. [Transaction isolation documentation](https://www.postgresql.org/docs/18/transaction-iso.html)

For task creation, accept an idempotency key and store its result in the same transaction as the task. A retry after a lost response must return the original task.

**Key decisions**

```text
D1  One application
    Context   : one team and about 20 requests/second (A1, capacity estimate)
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : F1-F3 fit one deployment and one transactional database
    Gave up   : independent deployment of individual modules
    Revisit if: separate teams need independent releases -> reconsider boundaries

D2  Managed PostgreSQL
    Context   : memberships, tasks, and concurrent edits (F1, F2)
    Options   : (a) relational database  (b) document database
    Chosen    : (a)
    Because   : F2 requires relationships and transactional permission checks
    Gave up   : schema-free document storage; migrations need care
    Revisit if: tuned queries miss N1 under measured load -> resize before splitting

D3  Refresh and polling
    Context   : shared changes may lag 30 seconds (A3)
    Options   : (a) polling while visible  (b) persistent push connections
    Chosen    : (a)
    Because   : even 200 polling clients add only about 6.7 requests/second
    Gave up   : instant updates and some redundant reads
    Revisit if: updates must appear within one second -> add server-sent events
```

**Failures and security**

```text
Failure             Detection           Mitigation                  Residual risk
App crashes         Health checks       Restart; rollback deploy     Brief interruption
Database down       Errors, probe       Restore or managed failover  Outage during recovery
Database slow       Query latency       Indexes, bounded pool,       Requests may fail
                                        statement timeouts
Conflicting edits   Version mismatch    Return 409; reload           User must reconcile
Wrong deletion      User report         Recover from backup          Recent data may be lost
Sign-in unavailable Login failures      Preserve valid sessions      New logins blocked
```

Check list permissions on every request, including requests using a guessed task ID. Use parameterized SQL, input limits, HTTPS, secure HTTP-only session cookies, CSRF protection, and a secrets manager. Keep task contents out of logs.

Use the existing company identity provider through OIDC. Check local account status on requests and provide session revocation when an employee is disabled; sign-in alone does not solve offboarding.

**Hosting and operations**

Use the company’s existing cloud, a managed application host, and managed PostgreSQL in the same region. Start with one application instance if short restart interruptions are acceptable. Keep the database private and backups independently recoverable.

Equivalent deployment choices are:

```text
Cloud        Application              Database
AWS          ECS on Fargate           RDS for PostgreSQL
Azure        Container Apps           Azure Database for PostgreSQL
Google Cloud Cloud Run                Cloud SQL for PostgreSQL
```

Provider documentation: [AWS RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/), [Azure hosting](https://learn.microsoft.com/azure/container-apps/overview), [Azure PostgreSQL](https://learn.microsoft.com/en-us/azure/postgresql/), [Google Cloud integration](https://docs.cloud.google.com/sql/docs/postgres/connect-run). Verify regional availability and selected-tier recovery features before deployment.

Budget for application compute, database capacity, backups, logs, and networking. The always-running database will likely dominate at this traffic level; obtain a regional quote before setting a dollar budget.

Monitor successful requests, p95 latency, database connections, and backup freshness. Enable point-in-time recovery sufficient for N2 and perform a restore drill before launch. Use backward-compatible migrations and retain the previous application release for rollback. The availability and recovery targets are goals to validate, not guarantees from this diagram.

**Implementation outline**

Use the language your team already maintains; TypeScript is a reasonable default.

```text
src/
  auth/        sign-in, sessions, account status
  lists/       lists, membership, authorization
  tasks/       validation, routes, task operations
  db/          queries, migrations, transaction helper
```

The critical update operation should look like this conceptual skeleton:

```typescript
interface TaskRepository {
  updateIfVersion(
    id: string, expectedVersion: number, patch: TaskPatch
  ): Promise<Task | null>;
}

async function updateTask(actor: User, input: UpdateTask) {
  validate(input);
  return db.transaction(async tx => {                 // D2
    const task = await tx.tasks.require(input.id);
    await tx.memberships.requireEditorLocked(actor.id, task.listId);
    const result = await tx.tasks.updateIfVersion(
      task.id, input.version, input.patch
    );
    if (!result) throw conflict();
    return result;
  });
}
```

The repository implements a conditional SQL update, increments `version`, and returns the updated row. Membership changes must use compatible locking. HTTP handling, timeouts, and error mapping are omitted here.

At **2,000 users**, keep this architecture and measure again. Add application replicas or database capacity when load tests justify them. Add a background worker when reminders or integrations introduce slow work.

Two details would refine the design: which hosting platform does your company already use, and are lists personal, shared, or both? I assumed an existing managed cloud and both list types.
