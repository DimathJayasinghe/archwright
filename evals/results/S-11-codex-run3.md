<!-- scenario: S-11 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 117
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Greenfield design · Standard depth · 200 employees

Use **one backend application, one managed PostgreSQL database, and your company’s existing sign-in**.  
Keep lists, tasks, and permissions together so updates can happen in one transaction.  
Prioritize access control, conflict handling, and tested backups.

**1. REQUIREMENTS AND NFRS**

Proposed scope and targets, subject to your company’s needs:

- **F1:** Create personal or shared lists; create, edit, complete, assign, and delete tasks.
- **F2:** Only list members can see tasks. Owners manage membership; editors change tasks; viewers read.
- **N1:** Target p95 API latency below 300 ms and 99.5% monthly availability.
- **N2:** Target recovery within four hours, losing at most 15 minutes of data.
- **A1:** 200 users, one small maintenance team, one geographic region.
- **A2:** Browser app; company SSO available; shared-list updates may appear after 30 seconds.
- **A3:** Attachments, offline editing, reminders, and external integrations are outside version one.

**2. NAPKIN MATH**

These are sizing assumptions, not measured traffic:

```text
Interactive traffic: 200 users × 100 requests/workday = 20,000 requests/day
Workday average:    20,000 / (8 × 3,600)              ≈ 0.7 requests/s
Interactive burst:  10 × average                    ≈ 7 requests/s
Polling ceiling:    200 active browsers / 30 seconds ≈ 7 requests/s
Design peak:        rounded combined traffic        ≈ 15 requests/s
Load-test target:   2 × design peak                  = 30 requests/s

Task growth:        200 users × 5 tasks × 250 workdays = 250,000 tasks/year
Storage assumption: 4 KB/task including index allowance ≈ 1 GB/year
Primary + backup:   roughly 2 GB/year, before retained recovery logs
Active working set: 200 users × 100 tasks × 4 KB       ≈ 80 MB
Peak responses:     15 requests/s × 20 KB              ≈ 300 KB/s
```

This is a small workload. Start with indexed database queries and a bounded connection pool. No application cache, message broker, or database partitioning is justified by these numbers.

**3. ARCHITECTURE**

The core entities are users, lists, list memberships, and tasks. Reads retrieve accessible lists or filtered tasks; writes update individual tasks and membership records. These relationships and transactional updates fit a relational database.

```text
┌──────────────────────────────┐
│ Browser                      │
└──────────────────────────────┘
       │ 1 HTTPS / JSON, synchronous
       ▼
┌──────────────────────────────┐
│ Backend application          │
│ Auth, lists, tasks, access    │
└──────────────────────────────┘
       │ 2 SQL transactions, synchronous
       ▼
┌──────────────────────────────┐
│ Managed PostgreSQL           │
│ Data, sessions, recovery logs │
└──────────────────────────────┘

Backend ──3 OIDC exchange, synchronous──▶ Company identity provider
Database ──4 scheduled backup, asynchronous──▶ Managed backup storage
```

The browser is untrusted. The backend authenticates users and authorizes every operation. Only the backend and controlled administrative access can reach the database.

**4. DATA MODEL AND API**

```text
users
  id PK, identity_issuer, identity_subject, display_name, disabled_at
  UNIQUE(identity_issuer, identity_subject)

lists
  id PK, name, created_by FK users

list_members
  list_id FK lists, user_id FK users, role
  PRIMARY KEY(list_id, user_id)
  role: owner | editor | viewer

tasks
  id PK, list_id FK lists, title, description, status,
  assignee_id FK users NULL, due_at NULL, version,
  created_by FK users, created_at, updated_at, deleted_at NULL
```

A personal list simply has one member. Validate that an assignee belongs to the list. Membership changes must preserve at least one owner.

Add indexes on membership by user, tasks by `(list_id, status, id)`, and assigned tasks by `(assignee_id, status, due_at)`.

```text
GET    /lists
POST   /lists
GET    /lists/{id}/tasks?status=open&cursor=...
POST   /lists/{id}/tasks
PATCH  /tasks/{id}
DELETE /tasks/{id}
PUT    /lists/{id}/members/{userId}
DELETE /lists/{id}/members/{userId}
```

Cap pages at 100 tasks. Read from the primary database so a user immediately sees their own changes.

Use a task `version` for optimistic concurrency: updates include the version previously read; stale edits receive `409 Conflict`. For creates, accept an idempotency key and store its request hash and result atomically with the task, preventing duplicate tasks after a lost response.

**5. REQUEST FLOWS**

```text
Read:
Browser ──1 GET tasks, sync──▶ Backend
Backend ──2 membership-filtered SELECT, sync──▶ Database
Backend returns authorized tasks and pagination cursor.

Update:
Browser ──1 PATCH task + version, sync──▶ Backend
Backend ──2 authorize and update in transaction, sync──▶ Database
Database commits only if membership permits and version matches.
Backend returns the new task/version, or 409 for a conflicting edit.
```

Check membership and perform the write in the same transaction, with locking coordinated with membership removal. This prevents a permission change racing an authorized write.

There is no application background-processing pipeline in version one.

**6. DECISIONS**

```text
D1  Application structure
    Context   : A1, approximately 15 requests/s
    Options   : (a) modular monolith  (b) microservices
    Chosen    : (a)
    Because   : A1 has one small team and a modest workload
    Gave up   : independent deployment of individual features
    Revisit if: multiple teams need independently released backend domains

D2  Persistent storage
    Context   : F2 requires related tasks, lists, and memberships
    Options   : (a) PostgreSQL  (b) document database
    Chosen    : (a)
    Because   : F2 benefits from joins, constraints, and atomic permission checks
    Gave up   : document-oriented schema flexibility
    Revisit if: measured load exceeds one tuned database's capacity

D3  Shared-list freshness
    Context   : A2 permits 30-second staleness
    Options   : (a) polling active pages  (b) server push
    Chosen    : (a), plus refresh after edits and on window focus
    Because   : all 200 browsers polling adds only about 7 requests/s
    Gave up   : immediate visibility of colleagues' edits
    Revisit if: users require updates within one second

D4  Hosting and recovery
    Context   : A1 small maintenance team; N1 tolerates modest downtime
    Options   : (a) managed app host and database  (b) self-managed VM
    Chosen    : (a), initially one app instance and one database primary
    Because   : A1 favors delegating infrastructure maintenance
    Gave up   : lowest possible infrastructure bill and full host control
    Revisit if: outages consume N1's budget -> add instances and database HA
```

**7. FAILURE MODES**

```text
Failure              Effect             Detection          Mitigation; residual risk
App crashes          Requests fail     Health probe       Auto-restart; brief interruption
DB unavailable       Reads/writes fail Error alert        Recover/restore; outage remains
DB slow              Requests pile up Query/pool metrics Timeouts, indexes; reject overload
Identity unavailable New login fails  Login monitoring   Valid sessions continue until expiry
Concurrent edits     Lost update risk Conflict metric    Version checks; user resolves conflict
Bad delete/migration Data lost/wrong   Audit, smoke tests Soft delete, restore; recovery takes time
Backup failure       Recovery gap     Backup-age alert   Repair and restore drills; gap persists
```

Return explicit errors when writes cannot be confirmed. Never show a task as saved merely because the request was sent.

**8. SECURITY AND ABUSE**

Use company OIDC sign-in and an approved employee group; an email-domain check alone is insufficient. Use secure, HttpOnly session cookies, CSRF protection, and server-side session revocation when employees leave.

Enforce list membership on reads, writes, and membership administration. Test cross-user access attempts. Validate input sizes, parameterize SQL, rate-limit requests, encrypt connections and storage, and keep credentials in the platform’s secret manager.

Log administrative and membership changes without recording task descriptions or tokens. Proposed retention: deleted tasks recoverable for 30 days; backups retained for 30 days, subject to company policy.

**9. DEPLOYMENT AND CLOUD MAPPING**

Use the company’s existing cloud and deployment tooling. These are alternative mappings; deploy to one provider:

```text
Provider      Application                   Database
AWS           ECS on Fargate                 RDS PostgreSQL
Azure         App Service                   Azure Database for PostgreSQL
Google Cloud  Cloud Run                     Cloud SQL for PostgreSQL
```

These service combinations are supported by the providers’ documentation: [AWS](https://repost.aws/knowledge-center/ecs-fargate-task-database-connection), [Azure](https://learn.microsoft.com/en-us/azure/postgresql/), [Google Cloud](https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run).

Use one approved region, a private database connection, separate production and staging environments, least-privilege runtime identity, and version-controlled deployment configuration. Configure continuous recovery logs and automated backups to meet N2; verify this with a restore exercise.

The initial deployment accepts zone outages. Add multi-zone redundancy if the availability requirement becomes stricter.

Cost depends mainly on minimum app capacity, database capacity, backups, and networking. Confirm regional pricing, recovery retention, connection limits, and networking charges before provisioning. Containers and standard PostgreSQL exports provide a straightforward exit path.

**10. OPERATIONS**

Track request success rate, p95 latency, database connection usage, slow queries, and backup freshness. Alert on sustained failures and recovery coverage exceeding the 15-minute loss target.

Before launch:

- Test permissions, simultaneous edits, and duplicate create retries.
- Load-test at 30 requests/s.
- Restore a backup and measure recovery time.
- Verify employee offboarding revokes access.

Deploy backward-compatible schema changes before dependent application changes. Keep the previous application version available for rollback. Assign an owner for outage response and backup failures.

**11. CODE SKELETON**

Assuming TypeScript; use your team’s existing language if different.

```text
src/
  auth/       # SSO, sessions, employee eligibility
  lists/      # Membership and roles
  tasks/      # Routes, validation, task operations
  db/         # Queries, transactions, migrations
  ops/        # Health checks and metrics
```

Illustrative update boundary:

```typescript
type TaskPatch = {
  version: number;
  title?: string;
  status?: "open" | "done";
};

interface TaskRepository {
  // Transactionally locks membership, authorizes, and checks task version.
  updateAuthorized(
    actorId: string,
    taskId: string,
    patch: TaskPatch,
    options: { timeoutMs: number }
  ): Promise<
    | { kind: "updated"; task: Task }
    | { kind: "not_found" }
    | { kind: "conflict" }
  >;
}

async function patchTask(req: AuthenticatedRequest) {
  const patch = validateTaskPatch(req.body);
  const result = await tasks.updateAuthorized(
    req.user.id, req.params.id, patch, { timeoutMs: 2000 }
  ); // D2: one transaction; no automatic retry of conflicting writes

  return mapResultToHttp(result); // 200, 404, or 409
}
```

This is a design skeleton; session handling, SQL migrations, validation, and repository implementation remain to be built.

**12. EVOLUTION**

At 2,000 users, keep the same architecture initially. Measure query performance, tune indexes and connection limits, then increase capacity. Add background jobs when reminders or integrations introduce slow external calls. Add push updates only when polling no longer meets the freshness requirement.

Two details would most affect implementation: **which cloud and SSO provider your company uses**, and **whether lists are personal, shared, or both**. This design assumes the existing company platform and both list types.
