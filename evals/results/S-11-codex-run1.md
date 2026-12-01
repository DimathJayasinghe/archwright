<!-- scenario: S-11 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 118
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Greenfield design — 200 employees, with hosting on your company’s existing platform.

Use one backend application, a managed PostgreSQL database, and company single sign-on.
Keep authentication, lists, and tasks as modules within the same application.
The main design concerns are permissions, simultaneous edits, and recovery from accidental deletion.

**Requirements and assumptions**

Assuming employees need private lists and shared team lists, with task titles, descriptions, assignees, due dates, and completion status.

```text
ID   Requirement or assumption
F1   Create, view, edit, complete, and delete tasks.
F2   Private lists plus shared lists with owner, editor, and viewer roles.
F3   Sign in using the company's existing identity provider.
N1   Proposed target: 95% of API requests complete within 300 ms.
N2   Proposed target: 99.5% monthly availability.
N3   Recovery targets: lose at most 15 minutes of data; restore within 4 hours.
A1   200 users, each making about 100 API requests per working day.
A2   10 new tasks per user per working day; 250 working days per year.
A3   One maintenance team, one hosting region, modest operating budget.
A4   Shared lists can refresh on navigation and every 30 seconds while visible.
```

Attachments, recurring tasks, notifications, and offline editing are outside the initial scope.

**Capacity**

```text
Interactive traffic: 200 × 100 = 20,000 requests/day
Daily average:       20,000 / 86,400 ≈ 0.23 requests/second
Burst estimate:      30 × daily average ≈ 7 requests/second
Polling ceiling:     200 visible clients / 30 seconds ≈ 7 requests/second
Initial load test:   25 requests/second, including concurrent edits

Annual new tasks:    200 × 10 × 250 = 500,000
Storage assumption:  2 KB/task including typical indexes
Annual task storage: about 1 GB; about 3 GB over three years
With one standby:   about 6 GB, excluding backups and database overhead
Response traffic:   25 requests/second × 10 KB ≈ 250 KB/second
```

These estimates support a small application and database. Start without a separate cache, queue, or search service.

**Architecture**

```text
┌───────────────────┐
│ Employee browser  │
└─────────┬─────────┘
          │ 1. HTTPS requests + session cookie (synchronous)
          ▼
┌────────────────────────────┐
│ Backend application        │
│ Auth │ Lists │ Tasks       │
└──────┬──────────────┬───────┘
       │              │ 2. Sign-in exchange (synchronous)
       │              ▼
       │       ┌─────────────────────┐
       │       │ Company identity    │
       │       │ provider            │
       │       └─────────────────────┘
       │ 3. Authorized queries / transactions (synchronous)
       ▼
┌────────────────────────────┐
│ Managed PostgreSQL         │
│ Data, memberships, sessions│
└────────────┬───────────────┘
             │ 4. Managed backup / log archival (asynchronous)
             ▼
┌────────────────────────────┐
│ Recoverable backups        │
└────────────────────────────┘
```

**Data model and API**

```text
users
  id PK, identity_issuer, identity_subject, display_name, disabled_at
  UNIQUE(identity_issuer, identity_subject)

lists
  id PK, name, created_by FK, created_at

list_members
  list_id FK, user_id FK, role: owner | editor | viewer
  PRIMARY KEY(list_id, user_id)

tasks
  id PK, list_id FK, title, description, assignee_id FK nullable,
  due_date nullable, completed_at nullable, version,
  created_at, updated_at, deleted_at nullable
```

A private list has only its owner as a member. Require every assignee to belong to the list. Prevent removal of its last owner.

Index memberships by `user_id`; index active tasks by `(list_id, completed_at, due_date, id)`. Paginate task results and cap page sizes.

```text
GET    /lists
POST   /lists
GET    /lists/:listId/tasks?status=open&cursor=...
POST   /lists/:listId/tasks
PATCH  /tasks/:taskId
DELETE /tasks/:taskId
PUT    /lists/:listId/members/:userId
DELETE /lists/:listId/members/:userId
```

Every operation checks membership on the server. Reads go to the primary database for read-after-write consistency.

Updates and deletes carry the task’s expected `version`. A stale version returns `409 Conflict`, allowing the client to reload instead of silently overwriting another person’s work. Creates use a client-generated UUID: repeating the same ID and payload returns the existing task; conflicting payloads return `409`.

**Request flows**

```text
Read:
Browser → API:     1. GET list tasks
API → Database:    3. Check membership and select authorized tasks
API → Browser:       Return paginated results

Edit:
Browser → API:     1. PATCH task with expected version
API → Database:    3. Transaction: check permission; conditional update
Database → API:       Commit updated task, or report version conflict
API → Browser:       Return success only after commit; otherwise 409
```

All arrows above are synchronous. Sign-in uses step 2; backups use step 4 independently of requests.

**Key decisions**

```text
D1  One modular application
    Context   : small team and low traffic (A1, A3)
    Options   : (a) modular monolith  (b) independently deployed services
    Chosen    : (a)
    Because   : estimated traffic does not justify distributed operations.
    Gave up   : independent deployment and scaling of individual modules.
    Revisit if: separate teams need independent releases -> consider extraction.

D2  Managed PostgreSQL
    Context   : tasks, memberships, and roles have relational constraints (F1, F2)
    Options   : (a) relational database  (b) document database
    Chosen    : (a)
    Because   : joins and transactions directly support authorization and edits.
    Gave up   : schema flexibility; changes require migrations.
    Revisit if: measured queries miss N1 after tuning -> reassess access patterns.

D3  Version-checked edits
    Context   : multiple employees can edit shared tasks (F2)
    Options   : (a) last write wins  (b) reject stale edits
    Chosen    : (b)
    Because   : F2 should not silently discard another employee's changes.
    Gave up   : clients need a conflict-resolution message.
    Revisit if: conflicts exceed 1% of edits -> consider field-level merging.

D4  Managed application hosting
    Context   : small maintenance team (A3)
    Options   : (a) managed hosting  (b) self-managed virtual machines
    Chosen    : (a)
    Because   : A3 favors reducing patching and deployment work.
    Gave up   : some infrastructure control and potentially higher hosting fees.
    Revisit if: company policy requires self-hosting -> use its existing platform.
```

**Failure modes**

```text
Failure               Detection          Mitigation                 Residual risk
API crashes           Health checks      Automatic restart          Brief interruption
Database unavailable  Errors, probe      Recovery runbook, backups  App unavailable
Database slow         Query latency      Indexes, bounded timeouts  Requests may fail
Concurrent edits      Version mismatch   Return 409; reload         User must resolve
Bad edit or deletion  User reports       Soft delete, restore       Old edits need backup
Identity outage       Login failures     Existing bounded sessions  New login unavailable
Backup failure        Backup-age alert   Restore drills             Recovery target at risk
```

Use a proposed 30-day soft-delete period. Backups must also cover corruption and physical data loss; soft deletion alone is insufficient.

**Security**

Use company SSO with an explicit tenant/application-access restriction. Authenticate using issuer and subject, rather than trusting an email domain. Keep server-side sessions in the database and use secure, HTTP-only cookies with CSRF protection.

Enforce list permissions on every query and mutation, validate inputs, parameterize SQL, and limit request sizes and rates. Record membership changes and destructive actions without logging task descriptions. Provide an account-disable operation that invalidates sessions.

**Deployment**

Use the company’s existing cloud and operational conventions. A managed application platform handles infrastructure operations; Azure App Service is one example supporting REST APIs. [Microsoft documentation](https://learn.microsoft.com/en-us/azure/app-service/overview)

```text
Platform       Application option       Database option
AWS            ECS Fargate              RDS for PostgreSQL
Azure          App Service              Azure Database for PostgreSQL
Google Cloud   Cloud Run                Cloud SQL for PostgreSQL
```

Treat these as candidate mappings; verify current regional features, pricing, backup retention, and recovery capabilities before selecting a tier.

Start in one region, with one application instance and managed database recovery. This accepts downtime during an instance or zone failure. Add application redundancy and a database standby if the agreed availability target requires it.

Expose only HTTPS ingress; keep database access restricted to the application. Use a secrets manager, separate production and staging, and reproducible deployment configuration. Fixed application/database costs and backup retention will dominate this workload; obtain a quote before committing to a budget.

**Operations**

Measure API success rate, p95 latency, database connections, storage, and backup age. Alert on sustained errors and missed backups. Test restoration against N3 before launch and periodically afterward.

Deploy through CI with authorization and concurrent-edit tests. Use backward-compatible schema migrations and retain the previous application release for rollback.

**Backend skeleton**

Assuming TypeScript; use your team’s established language if it differs.

```text
src/
  auth/           SSO, sessions, account disable
  lists/          membership and role rules
  tasks/          routes and task operations
  db/             queries and migrations
```

```ts
type TaskPatch = {
  expectedVersion: number;
  title?: string;
  completed?: boolean;
};

interface TaskRepository {
  // Executes permission check and conditional update in one transaction.
  updateAuthorized(
    actorId: string,
    taskId: string,
    patch: TaskPatch
  ): Promise<"not_found" | "conflict" | Task>;
}

async function patchTask(req: AuthenticatedRequest) {
  const input = validateTaskPatch(req.body);
  const result = await tasks.updateAuthorized(
    req.user.id, req.params.taskId, input
  ); // D2, D3

  if (result === "not_found") return response(404);
  if (result === "conflict") return response(409);
  return response(200, result);
}
```

The repository locks the relevant membership while checking permission, then updates the task with `WHERE id = ... AND version = ...`, incrementing `version` on success. Membership removal must coordinate through that same row. PostgreSQL row locks support this transaction boundary. [PostgreSQL documentation](https://www.postgresql.org/docs/current/explicit-locking.html)

Set bounded connection, statement, and request timeouts. Do not automatically retry an ambiguous write unless its idempotency is established. Session middleware, validation, SQL migrations, and error mapping are omitted from this illustrative skeleton.

**Evolution and open choices**

At 2,000 employees, keep the same architecture initially and load-test it. Tune queries and application capacity from measurements. Add a worker when reminders or integrations introduce slow background work; add push updates when the polling delay becomes a product problem.

Three choices would materially refine this design:

- Which hosting platform does your company use? Default: its existing managed platform.
- Are lists private, shared, or both? Default: both.
- Are reminders and recurring tasks required at launch? Default: neither.
