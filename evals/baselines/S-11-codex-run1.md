<!-- scenario: S-11 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7404
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

For about 200 employees, I’d use **one backend application and a relational database**, deployed on your company’s existing infrastructure. This should be straightforward to operate and leave plenty of room for growth.

I’ll assume employees need private lists, shared team lists, task assignment, due dates, and completion tracking.

```mermaid
flowchart LR
    UI[Web app] --> API[Backend API]
    API --> SSO[Company sign-in]
    API --> DB[(Relational database)]
    Worker[Reminder worker] --> DB
    Worker --> Email[Company email service]
```

**Application structure.** Keep authentication, lists, tasks, and notifications as modules in a single codebase. Use your team’s familiar language and framework. A separate worker process from the same codebase can handle reminders if those are required. At this size, microservices, a dedicated search engine, and a cache would add operational work without a demonstrated need.

**Data model:**

| Table | Main fields |
|---|---|
| `users` | ID, identity-provider subject, display name, email, active status |
| `lists` | ID, title, owner ID, created timestamp |
| `list_members` | List ID, user ID, role: owner/editor/viewer |
| `tasks` | ID, list ID, title, description, status, assignee ID, due date, version, timestamps |
| `task_events` | Task ID, actor ID, action, timestamp |
| `notification_jobs` | Task ID, recipient ID, scheduled time, delivery status, deduplication key |

A private list has only its owner as a member. Shared lists add members explicitly. Use foreign keys and unique membership constraints; index tasks by list and by assignee/status/due date.

**Sign-in and permissions.** Integrate with company single sign-on. Enforce list membership on every API operation, including search and task lookup by ID. Owners manage membership, editors change tasks, and viewers read. Assignees must belong to the list. Deactivated employees lose access; an administrator can transfer ownership when someone leaves.

**API shape:**

```text
GET    /me
GET    /lists
POST   /lists
PATCH  /lists/{id}
PUT    /lists/{id}/members/{userId}
DELETE /lists/{id}/members/{userId}

GET    /tasks?listId=…&assigneeId=…&status=…&cursor=…
POST   /lists/{id}/tasks
PATCH  /tasks/{id}
DELETE /tasks/{id}
```

Use pagination, validated inputs, and consistent errors. Task updates include the version the client last read; return a conflict if another person has changed it. Save each mutation and its activity event in one transaction.

**Reminders and collaboration.** Start with refresh on navigation and periodic polling while a shared list is open. Add live updates only if users need them. Reminder jobs should retry transient failures and recheck the task’s current due date and completion status before sending.

**Deployment and reliability.** Run the API with automatic restart, health checks, HTTPS, managed secrets, and database backups. Define recovery expectations and test restoring a backup. Monitor errors, latency, database capacity, and failed reminder jobs. Keep task descriptions out of application logs.

Before implementation, the most consequential assumption to validate is **whether tasks are private, team-shared, or company-visible**. That decision determines the permission model; employee count alone does not.
