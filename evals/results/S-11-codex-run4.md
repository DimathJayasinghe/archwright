<!-- scenario: S-11 | agent: codex | variant: skill | run: 4
     date: 2026-12-02 | exit: 0 | seconds: 81
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Greenfield design, standard depth. **Use one backend application, one managed PostgreSQL database, and your company’s existing sign-in system.**
For 200 employees, the main concerns are permissions, reliable saves, and backups.
Deploy on the platform your company already operates.

Assumptions and targets:

- **F1:** Create, edit, complete, and delete tasks; organize them into private or shared lists.
- **F2:** Shared lists have owners, editors, and viewers. Tasks can have an assignee and due date.
- **A1:** 200 users, one small development team, one region.
- **A2:** Initially exclude attachments, offline editing, and instant collaboration.
- **N1:** Proposed targets: p95 API latency below 300 ms and 99.5% monthly availability.
- **N2:** Prevent unauthorized access and silently overwritten edits. Recovery targets: at most 15 minutes of lost data and restoration within four hours, verified through restore exercises.

The workload is small. Assuming 100 API requests per employee per workday, average traffic is `200 × 100 / 28,800 = 0.69 requests/second`. A 20× burst is about **14 requests/second**. Assuming 1,000 stored tasks per employee and 2 KB per task, task data is approximately **400 MB**; allow roughly 1.2 GB including indexes and overhead, with backups additional. These are planning assumptions, not measured capacity.

The data consists of users, lists, list memberships, and tasks. The main access patterns are “tasks in this list” and “tasks assigned to me,” filtered by completion status and due date. Those relationships and atomic updates fit a relational database.

```text
Browser
   │
   ├── 1. Company sign-in through backend (HTTPS, synchronous)
   │                                  → Existing identity provider
   │
   └── 2. Task and list requests (HTTPS, synchronous)
                         ↓
                 Backend application
                 Authentication, permissions,
                 lists, tasks, validation
                         │
                         └── 3. Queries / transactions (SQL, synchronous)
                                             ↓
                                     Managed PostgreSQL
```

Keep authentication, lists, and tasks as modules within the same application.

A minimal schema and API:

```text
users        id PK, identity_subject UNIQUE, display_name, active
lists        id PK, name, owner_id FK
list_members list_id FK, user_id FK, role; PK(list_id, user_id)
tasks        id PK, list_id FK, title, description, status,
             assignee_id FK nullable, due_at nullable,
             version, created_at, updated_at

GET    /lists
POST   /lists
GET    /lists/:id/tasks?status=open&cursor=...
POST   /lists/:id/tasks
PATCH  /tasks/:id                 {changes, expectedVersion}
DELETE /tasks/:id                 {expectedVersion}
PUT    /lists/:id/members/:userId  {role}
```

Index memberships by user, and tasks by `(list_id, status, due_at, id)` and `(assignee_id, status, due_at, id)`. Limit page sizes. Validate that an assignee belongs to the list.

Read and write flows are straightforward:

```text
Read:  session → active-user check → membership check → indexed query → response
Write: session → validate input → transaction:
       check permission → update matching version → commit → response
```

Read from the primary database so a saved change is immediately visible. If another person edited the task first, return `409 Conflict` and let the client reload. Have clients generate task IDs so retrying a create after a timeout cannot produce duplicate tasks.

The key decisions are:

```text
D1  One application
    Context   : A1, approximately 14 peak requests/s
    Options   : (a) modular monolith (b) independently deployed services
    Chosen    : (a)
    Because   : A1 has one small team and a modest workload
    Gave up   : independent deployment of individual features
    Revisit if: separate teams need independent release schedules

D2  Managed PostgreSQL
    Context   : F1/F2 require relationships; N2 requires safe updates
    Options   : (a) PostgreSQL (b) document database
    Chosen    : (a)
    Because   : memberships, assignments, and task edits fit transactions
    Gave up   : flexible document storage without schema migrations
    Revisit if: measured database saturation persists after query tuning

D3  Refresh on navigation and after edits
    Context   : A2 excludes instant collaboration
    Options   : (a) ordinary HTTP requests (b) persistent live connections
    Chosen    : (a)
    Because   : F1/F2 do not require immediate delivery of others' edits
    Gave up   : immediate visibility of changes from other users
    Revisit if: users require shared changes to appear within two seconds
```

Plan for these failures:

```text
# Component  Failure        Effect              Detect          Mitigate
1 Backend    Crash          Requests fail       Health probe    Restart; deploy rollback
2 Database   Unavailable    Reads/writes fail   Error alert     Recovery runbook; backups
3 Database   Slow queries   UI becomes slow     Query latency   Indexes; bounded queries
4 Task edit  Stale version  Potential overwrite Conflict count  Atomic version check
5 Identity   Provider down  New logins fail     Login errors    Preserve valid sessions
```

A single application instance and a single-zone database can still cause downtime during recovery. Choose redundancy if the agreed availability target requires it; backups alone do not provide availability.

For security, use company SSO with a tenant restriction and explicit employee access. Check list permissions on **every** request, including requests made directly by task ID. Use secure HTTP-only session cookies, CSRF protection, parameterized SQL, input limits, encrypted connections, and managed secrets. Check active-user status on requests so offboarding can revoke access. Avoid logging task descriptions.

Host the application and database in one region, with database access restricted to the application. Suitable mappings are [AWS Elastic Beanstalk with RDS](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/AWSHowTo.RDS.html) or [Google Cloud Run with Cloud SQL](https://docs.cloud.google.com/sql/docs/postgres/connect-run). Choose the company’s existing equivalent where possible. The database, backups, and minimum application capacity will drive cost; obtain a regional quote before selecting instance sizes.

Track request latency, errors, database connections, and backup success. Alert on sustained failures. Use automated deployments, backward-compatible database migrations, and periodic restore exercises. Test permissions, concurrent edits, retry behavior, and the estimated peak workload before launch.

An illustrative TypeScript layout is:

```text
src/auth/       SSO, sessions, active-user checks
src/lists/      membership and role enforcement
src/tasks/      routes, validation, task service
src/db/         queries, migrations, transactions
```

The critical update operation is:

```sql
-- D2: inside a transaction after checking and protecting authorization.
UPDATE tasks
SET title = $1, version = version + 1, updated_at = now()
WHERE id = $2 AND version = $3
RETURNING *;
-- No matching version: return 409; never silently overwrite.
```

At **2,000 users**, keep this architecture initially and load-test it. Tune queries and instance sizes before introducing extra infrastructure. Add background jobs when reminders or integrations become requirements.

The two details that would most change this design are your existing hosting platform and whether lists are personal, shared, or both; the defaults above assume an existing managed platform and both list types.
