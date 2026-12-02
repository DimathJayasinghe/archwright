<!-- scenario: S-11 | agent: codex | variant: skill | run: 5
     date: 2026-12-02 | exit: 0 | seconds: 121
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Mode: Greenfield design, standard depth.

**Use one backend application, one managed PostgreSQL database, and your company’s existing single sign-on.** For 200 people, permissions, reliable saves, and easy maintenance matter more than scaling infrastructure.

**1. Requirements and assumptions**

- **F1:** Create, edit, complete, delete, and filter tasks by list, assignee, status, and due date.
- **F2:** Support private lists and shared lists with owner, editor, and viewer roles.
- **A1:** All 200 employees may use the app; assume 100 API requests per employee per workday.
- **A2:** Start with a web app in one region, maintained by a small team. Attachments, offline editing, reminders, and live collaboration are outside the initial scope.
- **N1:** Proposed targets: p95 API latency below 300 ms and 99.9% monthly availability.
- **N2:** Proposed recovery targets: at most 15 minutes of lost data and restoration within four hours, verified through restore drills.

**2. Capacity**

At the assumed usage:

```text
Average traffic: 200 × 100 requests / 28,800 workday seconds ≈ 0.7 requests/s
Planning peak:   20 × average                              ≈ 14 requests/s
Task growth:     200 × 5 new tasks × 250 workdays           = 250,000 tasks/year
Raw storage:     250,000 × assumed 2 KB/task                ≈ 500 MB/year
With indexes:    assume 3× raw storage                     ≈ 1.5 GB/year
```

Backups and any standby add storage beyond this estimate. Even substantial growth should fit comfortably in a small relational database; validate the proposed deployment at 20 requests/second.

**3. Architecture**

The underlying relationships are employees, lists, memberships, and tasks. Common operations read a list’s tasks or update a single task after checking membership.

```text
Browser
  │
  ├── 1. Company sign-in (HTTPS, synchronous) ──> Company identity provider
  │
  └── 2. Task requests (HTTPS, synchronous) ────> Backend application
                                                    │
                                                    └── 3. Queries / transactions
                                                        (SQL, synchronous)
                                                              │
                                                              ▼
                                                       PostgreSQL
```

Keep authentication, list permissions, and task management as modules within one deployable application. Use your team’s familiar framework.

**4. Data model and API**

```text
users
  id PK, identity_issuer, identity_subject, display_name, active
  UNIQUE(identity_issuer, identity_subject)

lists
  id PK, name, created_by FK, created_at

list_members
  list_id FK, user_id FK, role
  PRIMARY KEY(list_id, user_id)

tasks
  id PK, list_id FK, title, description, status,
  assignee_id FK nullable, due_at nullable,
  created_by FK, created_at, updated_at, version
```

A private list has only its owner as a member. Assignment does not grant access; an assignee must already belong to the list. Prevent removal of the last owner.

Index `list_members(user_id, list_id)` and `tasks(list_id, status, due_at, id)`. Add an assignee index when implementing “My tasks.”

```text
GET    /lists
POST   /lists
GET    /lists/:id/tasks?status=open&cursor=...
POST   /lists/:id/tasks
PATCH  /tasks/:id
DELETE /tasks/:id
PUT    /lists/:id/members/:userId
DELETE /lists/:id/members/:userId
```

Return at most 100 tasks per page. Read directly from the primary database for immediate visibility of committed changes.

Use a `version` field for edits: update only when the submitted version matches, otherwise return `409 Conflict`. This prevents one employee silently overwriting another employee’s changes.

**5. Request flows**

```text
Read:
Browser → authenticate → check list membership → query tasks → return page

Edit:
Browser → authenticate → validate input → transaction:
  check editor permission → update matching task version → commit → return task
```

For creation, accept a client-generated request ID with a unique database constraint so retries cannot create duplicate tasks. Store the request ID and task in the same transaction.

**6. Decisions**

```text
D1  Application structure
    Context   : A1 gives about 14 requests/s at the planning peak.
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : F1 and F2 share data and fit one small application.
    Gave up   : independent deployment of individual modules.
    Revisit if: separate teams repeatedly block each other's releases.

D2  Storage
    Context   : F2 requires relationships and consistent permission checks.
    Options   : (a) PostgreSQL  (b) document database
    Chosen    : (a)
    Because   : memberships, tasks, and owners benefit from constraints and transactions.
    Gave up   : schema flexibility; changes require migrations.
    Revisit if: measured workloads remain too slow after indexing and query tuning.

D3  Refresh behavior
    Context   : A2 excludes live collaboration.
    Options   : (a) refresh on navigation/save  (b) persistent live connections
    Chosen    : (a)
    Because   : F1 does not require instant updates from other employees.
    Gave up   : other people's edits appear only after refreshing.
    Revisit if: users require shared changes to appear within five seconds.
```

**7. Failure modes**

```text
#  Component  Failure          Effect             Detect           Mitigate
1  Backend    Process down     Requests fail      Health checks    Automatic restart
2  Database   Down             Reads/writes fail  Connection alert Managed recovery
3  Database   Slow query       Requests stall     Latency metrics  Indexes, timeouts
4  Identity   Sign-in outage   New logins fail    Login monitoring Preserve valid sessions
5  App/data   Faulty edit      Incorrect tasks    Tests, reports   Version checks, backups
```

Return a clear save failure when persistence fails. Never display a successful save before commit. Regional outages remain a residual risk with this single-region design.

**8. Security**

Use company SSO and restrict access to explicitly authorized employees. Check list membership on every request, including direct task URLs; an unguessable task ID is not authorization.

Use secure, HttpOnly session cookies, CSRF protection, parameterized SQL, input size limits, encrypted connections, and managed secrets. Revoke app access when employees leave. Log permission changes without logging task descriptions or authentication tokens.

**9. Deployment**

Use your company’s existing managed application platform and managed PostgreSQL service. Keep the database privately accessible and use a separate application database role with limited privileges.

One verified example is **Cloud Run with Cloud SQL for PostgreSQL**; these services support this application-and-database arrangement. [Cloud Run documentation](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run), [Cloud SQL documentation](https://docs.cloud.google.com/sql/docs/postgres/introduction).

Start with one small application instance if brief restart interruptions are acceptable. Use redundant application instances and database high availability if the proposed availability target requires them. Database uptime, backups, and minimum compute capacity will likely dominate costs; price the chosen region and configuration before committing.

**10. Operations**

Track request success rate, p95 latency, database connections, slow queries, and backup failures. Alert on sustained failures and failed backups.

Enable point-in-time recovery and test restores quarterly against N2. Deploy through CI with permission tests, concurrent-edit tests, and a small load test. Keep schema migrations backward compatible so the previous application version can be restored safely.

**11. Implementation skeleton**

With no stack specified, a TypeScript structure could be:

```text
src/
  auth/          SSO and sessions
  lists/         membership and roles
  tasks/         routes, validation, task service
  db/            queries and migrations
  observability/ request logs and metrics
```

The critical edit operation, shown as pseudocode:

```typescript
async function updateTask(actor, taskId, expectedVersion, patch) {
  return db.transaction(async tx => {
    // D2: permission changes and edits must use a consistent locking protocol.
    await requireEditorWithMembershipLock(tx, actor, taskId);

    const updated = await tx.updateTaskWhereVersionMatches(
      taskId, expectedVersion, validatedTaskFields(patch)
    );

    if (!updated) throw conflict("Task changed; refresh before saving.");
    return updated; // Transaction commits before the HTTP success response.
  });
}
```

Membership removal must respect the same locking protocol so revocation cannot race an authorized edit. PostgreSQL supports transaction-held row locks for this coordination. [PostgreSQL locking documentation](https://www.postgresql.org/docs/current/explicit-locking.html).

**12. Evolution**

At 2,000 employees, retain the same design and measure it again. Add application capacity or tune database queries when latency measurements justify it. Add a background worker when reminders or integrations become requirements.

The choices most likely to change this design are your existing hosting platform, whether lists are shared, and whether employees need offline or live editing. The defaults above are managed hosting, shared lists, and online editing with explicit refresh.
