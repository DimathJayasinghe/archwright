<!-- scenario: S-11 | agent: opencode | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 332 | model: not recorded (stderr banner not parsed then)
     prompt: Design the backend for a to-do list app used by about 200 people at my company. -->

Here's a complete backend design for a to-do list app for ~200 employees at one company. I checked the working directory — it's empty, so this is a greenfield design; nothing here assumes an existing stack, and you can adjust the tech picks to whatever your org already runs.

I'll state assumptions, give a recommended architecture and stack, a concrete data model, API shape, auth/permissions, concurrency and sync, then the operational concerns (notifications, search, attachments, background jobs, privacy, reliability, observability, security, scaling, deployment, testing), a phased rollout, and open questions. Where I make a choice, I say why and what the alternative is.

---

## 1. Context and assumptions

**Assumptions** (flag any that are wrong; the design changes accordingly):

- ~200 users, one company, no public signup. **Single tenant** is enough; still scope every row by `org_id` so multi-tenancy isn't a rewrite later.
- Corporate SSO. Employees shouldn't manage a separate password.
- Clients: web + mobile (and possibly a CLI/API). **REST JSON API** is the contract; realtime is an enhancement, not a requirement.
- Teams/groups within the company, shared lists, assignment, comments, due dates, reminders, subtasks, tags, attachments. "To-do list" minimum is a title + done flag; the rest is layered on.
- Compliance posture unknown. Build **privacy-friendly by default** (data minimization, audit, encryption, soft delete + retention, export/delete on request).
- "200 people" is **small scale**. The hard parts are correctness, permissions, and reliability — not throughput. Don't build a distributed system.

**Explicit non-goals for v1**: CRDT collaborative editing, multi-region, sharding, public multi-tenant SaaS, native mobile apps (backend serves any client).

---

## 2. Architecture at a glance

A **modular monolith** + an async worker, not microservices. At 200 users, the operational cost of microservices buys nothing.

```
                         ┌──────────────┐
   Web / Mobile / API ──►│  Edge / CDN  │  TLS, static assets, WAF
                         └──────┬───────┘
                                │
                         ┌──────▼───────────────────────────────┐
                         │  API service (stateless, N replicas) │
                         │  REST /v1  +  WS /ws  +  SSE /events │
                         │  ┌─────────────────────────────────┐ │
                         │  │ modules: auth, users, teams,    │ │
                         │  │ lists, todos, comments, tags,   │ │
                         │  │ attachments, notifications,     │ │
                         │  │ reminders, search, audit, admin │ │
                         │  └─────────────────────────────────┘ │
                         └──────┬───────────────┬───────────────┘
                                │               │
                ┌───────────────▼──┐      ┌─────▼─────────┐
                │   PostgreSQL     │      │     Redis     │
                │  (source of      │      │ cache, pub/   │
                │   truth, FTS,    │      │ sub, rate     │
                │   queue)         │      │ limit, locks  │
                └───────────────┬──┘      └───────────────┘
                                │
                         ┌──────▼────────────────┐
                         │  Worker (same repo)   │
                         │  reminders, recurrence│
                         │  email, webhooks,     │
                         │  exports, cleanup     │
                         └───────┬───────────────┘
                                │
                         ┌──────▼────────────┐      ┌──────────────┐
                         │ Object storage    │      │  IdP (OIDC)  │
                         │ S3-compatible     │      │  SSO / SCIM  │
                         │ attachments       │      │              │
                         └───────────────────┘      └──────────────┘
                                                   ┌──────────────┐
                                                   │ Email / SMTP │
                                                   └──────────────┘
```

**Invariants**: API service is stateless (scale horizontally); PostgreSQL is the single source of truth; realtime fan-out goes through Redis pub/sub; all side effects (email, webhooks, scheduled jobs) go through the worker via a DB-backed queue; every mutation writes an audit event.

---

## 3. Recommended technology stack

One concrete pick, with rationale. If your org has a house language, port the structure — the architecture matters more than the language.

- **Language/runtime: TypeScript on Node.js 22 (LTS).** Type sharing with TS clients, fast startup, huge ecosystem. *(Python + FastAPI + SQLAlchemy + PostgreSQL, or .NET, are equally defensible; don't mix.)*
- **HTTP framework: Fastify.** Low overhead, JSON schema validation, plugin system. *(NestJS if you want DI/structure enforced; Express if you must.)*
- **ORM/query builder: Drizzle ORM** (thin, type-safe SQL, great migrations). *(Prisma; or plain `pg` + hand-written SQL for full control.)*
- **Database: PostgreSQL 16.** JSONB, full-text search + `pg_trgm`, `citext`, `LISTEN/NOTIFY`, row-level security option, robust transactions, `SKIP LOCKED` for a queue. No other DB needed.
- **Cache / pub-sub / rate limiting: Redis.** Optional but simple; realtime fan-out + idempotency cache. *(Could start without it; 200 users barely needs it.)*
- **Queue: pg-boss** (Postgres-backed) or a Redis queue (BullMQ). Fewer moving parts with pg-boss. *(At scale, a dedicated queue; not needed here.)*
- **Object storage: S3-compatible** (AWS S3 / MinIO / Cloudflare R2). Signed upload/download URLs; app never proxies file bytes. **CDN** in front for downloads.
- **Auth: OIDC OpenID Connect** with authorization-code + PKCE against the company IdP (Okta, Microsoft Entra ID, Google Workspace, Keycloak). **JWT** access tokens + rotating refresh tokens; optional **SCIM** for provisioning. *(If no IdP exists, run Keycloak yourself or fall back to local email+password with argon2 — but SSO is strongly preferred for 200 employees.)*
- **Realtime: WebSocket** (e.g. `ws`) + Redis pub/sub; **SSE** as a simpler fallback. Optional; v1 can be poll-based.
- **Observability: OpenTelemetry** (traces + metrics), structured JSON logs (pino), `/healthz` `/readyz`, Sentry-style error tracking, Prometheus/Grafana or a hosted APM.
- **Validation: Zod / JSON Schema.** **API docs: OpenAPI 3.1** generated from code; serve Swagger UI.
- **Testing: Vitest + Testcontainers** (real Postgres), contract tests, Playwright for end-to-end on clients.
- **Deploy: containers**, CI/CD, **Postgres migrations** (Drizzle Kit) run as a gated job, **12-factor config**, secrets manager. Kubernetes or a simpler PaaS; `docker-compose` for local.

---

## 4. Core domain model

### Entities

- **Organization** — the company (one row for now). `id`, `name`, `slug`, `created_at`. Keep `org_id` on everything for isolation.
- **User** — person. `id`, `org_id`, `oidc_sub`, `email (citext, unique)`, `name`, `avatar_url`, `time_zone`, `locale`, `is_active`, `role` (`admin`/`member`), timestamps, `deleted_at`. Employees are **provisioned from the IdP** (just-in-time or SCIM); no self-service signup.
- **Team** — group. `id`, `org_id`, `name`, `slug`, `description`, archived. **TeamMember** (`team_id`, `user_id`, `role`: `admin`/`member`).
- **List** (project/todo-list). `id`, `org_id`, `owner_id`, `name`, `description`, `visibility` (`private`/`team`/`org`), `team_id` (nullable), `color`, `archived_at`, `version`, timestamps, `deleted_at`. **ListMember** (`list_id`, `user_id`, `role`: `owner`/`editor`/`viewer`, `added_at`).
- **Todo** — a task. Core + optional fields:
  - `id`, `list_id`, `parent_id` (nullable → subtasks; depth-limited, e.g. one level),
  - `title`, `description` (Markdown),
  - `status` (`open`/`in_progress`/`done`/`cancelled`) + `completed_at` + `completed_by`; minimum viable is `done bool`,
  - `priority` (`0` none / `1` low / `2` medium / `3` high, or P1–P4),
  - `assignee_id` (nullable) + `assigned_by` + `assigned_at`; **TodoAssignee** if multi-assignee,
  - `created_by`, `due_at` (UTC `timestamptz`, nullable) + `due_on` (date for all-day) + `due_tz`, `start_at` (nullable),
  - `position` (fractional-index string; ordering within list/section; see §6),
  - `recurrence` (JSONB RRULE + next occurrence; see §8),
  - `version` (bigint; optimistic concurrency; see §6),
  - timestamps, `deleted_at`.
- **Section** (optional kanban column / list group). `id`, `list_id`, `name`, `position`.
- **Tag** — label. `id`, `org_id`, `name`, `color`; **TodoTag** (`todo_id`, `tag_id`).
- **Comment** — on a todo. `id`, `todo_id`, `author_id`, `body`, `parent_id` (threads, optional), timestamps, `deleted_at`. **Mention** (`comment_id`, `user_id`) for @-mentions.
- **Attachment** — file. `id`, `todo_id`, `comment_id` (nullable), `uploader_id`, `storage_key`, `filename`, `content_type`, `size_bytes`, `checksum`, `scan_status`, timestamps. See §9.
- **Reminder** — `id`, `todo_id`, `user_id`, `remind_at`, `channel`, `sent_at`, `snoozed_until`. See §8.
- **Notification** — in-app. `id`, `user_id`, `type`, `payload` (JSONB), `read_at`, `created_at`. See §8.
- **ActivityLog / AuditLog** — `id`, `org_id`, `actor_id`, `action`, `entity_type`, `entity_id`, `before`/`after` (JSONB), `request_id`, `ip`, `user_agent`, `created_at`. Separate table; append-only. See §10.
- **SavedView** (optional) — filters/sort for a user. `id`, `user_id`, `list_id`, `name`, `query` (JSONB).
- **ApiToken** — `id`, `user_id`, `name`, `token_hash`, `scopes`, `last_used_at`, `expires_at`, `revoked_at`. See §5.
- **Session / RefreshToken** — `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at`, `created_ip`, `user_agent`. See §5.
- **Webhook** (optional) — `id`, `org_id`, `url`, `secret`, `events`, `active`. See §11.
- **IdempotencyKey** — `key`, `user_id`, `endpoint`, `request_hash`, `response`, `status`, `created_at`. See §6.

### Schema sketch (PostgreSQL)

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE organizations (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  slug        citext UNIQUE NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TYPE member_role AS ENUM ('owner','admin','member');
CREATE TYPE list_role   AS ENUM ('owner','editor','viewer');
CREATE TYPE todo_status AS ENUM ('open','in_progress','done','cancelled');

CREATE TABLE users (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES organizations(id),
  oidc_sub    text NOT NULL,
  email       citext NOT NULL,
  name        text NOT NULL,
  avatar_url  text,
  time_zone   text NOT NULL DEFAULT 'UTC',
  locale      text NOT NULL DEFAULT 'en',
  role        member_role NOT NULL DEFAULT 'member',
  is_active   boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  deleted_at  timestamptz,
  UNIQUE (org_id, oidc_sub),
  UNIQUE (org_id, email)
);

CREATE TABLE teams (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES organizations(id),
  name text NOT NULL,
  slug citext NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  archived_at timestamptz,
  UNIQUE (org_id, slug)
);

CREATE TABLE team_members (
  team_id uuid NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role text NOT NULL DEFAULT 'member',
  PRIMARY KEY (team_id, user_id)
);

CREATE TABLE lists (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES organizations(id),
  owner_id    uuid NOT NULL REFERENCES users(id),
  team_id     uuid REFERENCES teams(id),
  name        text NOT NULL,
  description text,
  visibility  text NOT NULL DEFAULT 'private',  -- private|team|org
  color       text,
  archived_at timestamptz,
  version     bigint NOT NULL DEFAULT 1,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  deleted_at  timestamptz
);

CREATE TABLE list_members (
  list_id  uuid NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  user_id  uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role     list_role NOT NULL DEFAULT 'editor',
  added_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (list_id, user_id)
);

CREATE TABLE todos (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id       uuid NOT NULL REFERENCES organizations(id),
  list_id      uuid NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  parent_id    uuid REFERENCES todos(id) ON DELETE CASCADE,
  section_id   uuid,                                 -- optional kanban section
  title        text NOT NULL,
  description  text,
  status       todo_status NOT NULL DEFAULT 'open',
  priority     smallint NOT NULL DEFAULT 0,
  assignee_id  uuid REFERENCES users(id),
  created_by   uuid NOT NULL REFERENCES users(id),
  due_at       timestamptz,
  due_on       date,
  due_tz       text,
  start_at     timestamptz,
  completed_at timestamptz,
  completed_by uuid REFERENCES users(id),
  position     text NOT NULL,                        -- fractional index
  recurrence   jsonb,                                -- {rrule, next_at, parent_id}
  version      bigint NOT NULL DEFAULT 1,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  deleted_at   timestamptz,
  -- simple FTS; index with a generated tsvector in practice
  search_vector tsvector GENERATED ALWAYS AS (
     to_tsvector('simple', coalesce(title,'') || ' ' || coalesce(description,''))
  ) STORED
);

CREATE TABLE tags (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES organizations(id),
  name text NOT NULL, color text,
  UNIQUE (org_id, name)
);
CREATE TABLE todo_tags (
  todo_id uuid NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
  tag_id  uuid NOT NULL REFERENCES tags(id)  ON DELETE CASCADE,
  PRIMARY KEY (todo_id, tag_id)
);

CREATE TABLE comments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  todo_id uuid NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
  author_id uuid NOT NULL REFERENCES users(id),
  body text NOT NULL,
  parent_id uuid REFERENCES comments(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz
);

CREATE TABLE attachments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  todo_id uuid REFERENCES todos(id) ON DELETE CASCADE,
  comment_id uuid REFERENCES comments(id) ON DELETE CASCADE,
  uploader_id uuid NOT NULL REFERENCES users(id),
  storage_key text NOT NULL,
  filename text NOT NULL,
  content_type text NOT NULL,
  size_bytes bigint NOT NULL,
  checksum text,
  scan_status text NOT NULL DEFAULT 'pending',  -- pending|clean|infected|error
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reminders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  todo_id uuid NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  remind_at timestamptz NOT NULL,
  channel text NOT NULL DEFAULT 'in_app',      -- in_app|email|push
  sent_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE notifications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  type text NOT NULL,
  payload jsonb NOT NULL,
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL,
  actor_id uuid,
  action text NOT NULL,
  entity_type text NOT NULL,
  entity_id uuid,
  before jsonb, after jsonb,
  request_id text, ip inet, user_agent text,
  created_at timestamptz NOT NULL DEFAULT now()
);
```

**Key indexes** (examples):

```sql
CREATE INDEX idx_todos_list      ON todos(list_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_todos_list_pos  ON todos(list_id, position) WHERE deleted_at IS NULL;
CREATE INDEX idx_todos_list_stat ON todos(list_id, status) WHERE deleted_at IS NULL;
CREATE INDEX idx_todos_assignee  ON todos(assignee_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_todos_due       ON todos(due_at) WHERE deleted_at IS NULL AND status <> 'done';
CREATE INDEX idx_todos_parent    ON todos(parent_id);
CREATE INDEX idx_todos_fts       ON todos USING gin(search_vector);
CREATE INDEX idx_todos_title_trgm ON todos USING gin(title gin_trgm_ops);
CREATE INDEX idx_reminders_due   ON reminders(remind_at) WHERE sent_at IS NULL;
CREATE INDEX idx_notif_user      ON notifications(user_id, created_at DESC);
CREATE INDEX idx_audit_entity    ON audit_log(entity_type, entity_id, created_at DESC);
```

### Conventions

- **UUID v4 primary keys** (no enumeration; safe to expose). *(ULID/UUIDv7 if you want sortable ids; then `position` ordering still needs its own column.)*
- **`timestamptz`, always UTC.** Convert to the user's `time_zone` at the edge. Store all-day due dates as `date`, not midnight.
- **`created_at` / `updated_at`** on everything; `updated_at` maintained by trigger or app. `version bigint` for optimistic concurrency.
- **Soft delete** (`deleted_at`) for todos/lists/comments/users; hard-delete only via a retention job. **Cascade** within a list.
- **`org_id` on every table** even in single-tenant mode; every query filters by it. Consider Postgres **row-level security** as defense in depth.
- **JSONB** for flexible fields (`recurrence`, `payload`, `recurrence`, saved-view `query`), not for things you filter/join on core paths.

---

## 5. Authentication and authorization

### Authentication (who you are)

- **OIDC authorization-code flow + PKCE.** Login redirects to the company IdP; backend exchanges code for tokens; **provision/update the `users` row** from `sub` + `email` + `name`. **No local passwords** (SSO only). Reject users not in the company tenant.
- **Access token: short-lived JWT** (5–15 min), signed, containing `sub`, `org_id`, `role`, `scope`, `exp`, `iat`, `jti`. Stateless verification.
- **Refresh token:** opaque, **hashed in DB**, **rotating** (each use invalidates the old; reuse detection revokes the family), httpOnly + SameSite=Lax/Secure cookie (web) or secure storage (mobile); or keep sessions server-side. **Logout revokes.**
- **Sessions** list + revoke-all per user ("sign out everywhere"); track IP/UA.
- **API tokens for automation:** personal access tokens / service accounts; **hash stored**, shown once; **scopes** (e.g. `todos:read`, `todos:write`, `lists:read`); expiry; revocable; rate-limited separately; audited. Service accounts (non-human users) for integrations.
- **SCIM** provisioning + deprovisioning from the IdP (deactivate user → `is_active=false`, revoke tokens). Sync roles/groups → teams.
- **CSRF** protection if cookie-based auth (SameSite + CSRF token on mutations); not needed for `Authorization: Bearer`.
- **Step-up / recent-auth** for sensitive admin actions; **MFA** delegated to IdP.

### Authorization (what you can do)

**RBAC + per-list ACL**, checked in the **service layer** (not just routes), on every request, and re-checked on each realtime event. Never trust client-supplied IDs.

- **Org roles:** `admin`, `member`. Admins manage users/teams/settings; members use the app. (`owner` for org creator.)
- **Team roles:** `admin`, `member`.
- **List roles:** `owner`, `editor`, `viewer`. Effective permission on a todo = role on its list.
- **Visibility:** `private` (owner + explicit list_members), `team` (members of `team_id` + list_members), `org` (everyone in org; possibly read-only unless editor). Compute accessible lists via a query/`WHERE`, not per-row app loops.
- **Assignment ≠ permission.** Being assigned a todo doesn't grant list access; you must already see the list.
- **Principle of least privilege** everywhere; DB app user has minimal grants; separate migration user; never run app as superuser; `RLS` optional.
- **Feature flags / org policy** for admin-configurable sharing rules (e.g. disallow org-wide lists).

Permission check pattern: `can(user, action, resource)`. Actions: `list.read`, `list.edit`, `list.share`, `list.delete`, `todo.create`, `todo.edit`, `todo.assign`, `todo.delete`, `comment.create`, `comment.delete`, `org.admin`. Load resource, resolve effective role, allow/deny. **404 vs 403:** return `404` for resources in lists you can't see (don't leak existence), `403` for known resources you can see but can't act on.

---

## 6. Concurrency, ordering, idempotency

This is where a "simple" app gets subtle. 

### Optimistic concurrency

- Every mutable entity has a `version`. Updates use `UPDATE ... SET version = version + 1 WHERE id = ? AND version = ?`. Zero rows → **409 Conflict**, return current server state. 
- HTTP: `ETag` = version; `If-Match` on `PATCH`/`DELETE`; `412 Precondition Failed`. Clients retry by re-fetching.
- **No long locks.** Keep transactions short. `SELECT ... FOR UPDATE` only for ordering-critical operations inside one transaction; `SKIP LOCKED` for queue workers.
- **Field-level merge** optional: clients send only changed fields; server applies patch; conflicts detected per version. Full CRDT only if collaborative rich-text editing is required (not v1).

### Ordering (drag-and-drop / reorder)

- Use **fractional indexing**: `position` is a sortable string. Inserting between A and B picks a key between them; no need to renumber siblings. Concurrent inserts between the same two items can produce duplicate keys → add a tiebreaker `(position, id)` and periodic rebalancing job. `numeric`/`double` works too but exhausts precision. Server assigns positions; clients don't invent colliding keys.
- Reorder endpoint: `PATCH /todos/{id}/position` with `{before_id, after_id}` or `{position}`. 

### Idempotency

- `Idempotency-Key` header on **POST/PATCH** (client-generated UUID). Store key + request hash + response; replay returns stored response; concurrent same-key requests serialize; mismatched body with same key → `422`. 24h TTL. Makes client retries safe (esp. offline sync and flaky networks).
- Natural idempotency where possible: `PUT` for full replace; set-based ops (`set status=done`, not `toggle`). `toggle` endpoints are dangerous under retry — prefer explicit `done: true/false`.

### Transactions & consistency

- Each request's mutations + audit + outbox run in **one DB transaction**. 
- **Outbox pattern** for events: write `notification`/`webhook`/job rows in the same transaction; worker picks them up after commit. No "DB committed but message lost."
- Realtime events emitted **after commit**.

---

## 7. Realtime and offline sync

### Realtime (optional but recommended)

- **WebSocket `/ws`** (or **SSE `/events`** for one-way, simpler, proxy-friendly). Authenticated; subscribe to `list:{id}` channels you have access to.
- Server pushes events: `todo.created`, `todo.updated`, `todo.deleted`, `todo.moved`, `comment.added`, `list.updated`, `notification.new`, etc. Include `version`, `entity_id`, `actor_id`, monotonic `seq`.
- **Redis pub/sub** fans out across API replicas. Authorization re-checked on subscribe; events filtered to lists you can see.
- **Reconnect + resync:** client sends `Last-Event-ID` / `since_seq`; server replays or tells client to refetch. 
- **Heartbeats** + backpressure. 

### Offline / multi-device sync (phase 2)

- **Pull-based sync:** `GET /sync?since=<cursor>` returns changes + deletions (tombstones) since a server `sync_token`; client stores it. 
- **Push-based sync:** `POST /sync` with queued local mutations (each with `Idempotency-Key` + base `version`); server applies, returns per-op results + new versions + conflicts; rejected ops reported.
- **Conflict policy:** last-write-wins per field by default; or server-wins; or surface conflicts to user. Keep it simple for v1; full CRDT (e.g. Yjs) only for collaborative text.
- **Soft-delete tombstones** propagate deletions to offline clients. 

---

## 8. Reminders, recurrence, notifications, time zones

### Time zones

- Store **UTC `timestamptz`**. Each user has `time_zone` (IANA). All-day `due_on` is a **date** in the user's zone. Parse natural language / local times **at input** using the user's zone; output UTC + render localized. **Reminder scheduling uses UTC** comparison; **"due tomorrow"** uses the user's local date. DST handled by the tz database, not arithmetic.

### Reminders

- `reminders` table; user picks offset or absolute time. **Worker scans `remind_at <= now() AND sent_at IS NULL`** (indexed; `SKIP LOCKED`; `LISTEN/NOTIFY` or short poll; at 200 users, 1-min poll is fine), sends via channel(s), marks `sent_at`, **dedupes**, respects user preferences + quiet hours + timezone. Snooze sets `snoozed_until`. 

### Recurrence

- Store **RRULE** (iCalendar, e.g. `FREQ=WEEKLY;BYDAY=MO`) + `next_at`. On completing a recurring todo, **materialize the next occurrence** (new todo or advance `next_at`); don't pre-generate infinitely. Handle DST, "end after N", "every N", "on the last day of month". Use a vetted RRULE library. Expose `recurrence` in API; provide next-occurrence preview. 

### Notifications

- **Channels:** in-app (always, `notifications` table) + **email** + optional **push** + **webhook**. 
- **Events:** assigned, unassigned, comment, mention, due-soon, overdue, reminder, list-shared, member-added, status-changed, digest. 
- **Per-user preferences** per event per channel; **unsubscribe**; **quiet hours**; **digest** option (daily/weekly summary email). **Dedupe** + **rate-limit**. 
- **Async via worker + outbox**; email via provider (SMTP / API) with **templates**, retries, bounce/complaint handling, **DKIM/SPF/DMARC**. Never notify users who can't see the list. 
- **Unread counts** for badge; mark read; "mark all read." 

---

## 9. Attachments

- **Object storage (S3-compatible).** App issues **presigned PUT URL** → client uploads directly to storage → client confirms → backend records metadata. **Presigned GET** (short expiry) for download; **CDN**; never proxy bytes through API. 
- **Validate:** allowlist content types; size cap; **scan for malware** (async `scan_status`; don't serve until `clean`); verify checksum; **safe filenames**; store under random `storage_key` (not user filename); serve with `Content-Disposition` + `X-Content-Type-Options: nosniff`; **no inline HTML/SVG** from untrusted users (XSS). 
- **Access control:** presigned URLs only for users with list access; short TTL; re-check on each request; private bucket. **Orphan cleanup** job (uploaded but never attached). **Per-attachment metadata** + audit. 
- **Images:** generate thumbnails/variants async; **EXIF strip**; lazy-load. 

---

## 10. Audit, privacy, retention

### Audit log

- Append-only `audit_log`. Record `actor`, `action`, `entity`, `before`/`after`, `request_id`, `ip`, `user_agent`, `created_at`. Admin-readable; exportable; tamper-evident (append-only role; consider hash-chain). Useful for security + compliance + debugging. Don't log secrets/PII unnecessarily.

### Privacy & data lifecycle

- **Minimize data.** Store only what's needed. 
- **Access/export:** `GET /me/export` (async job → downloadable archive). 
- **Deletion:** `DELETE /me` schedules account deletion; personal data erased/anonymized; user-owned content reassigned or deleted per policy; tombstones for sync. **Deactivate** (offboarding) vs **delete** distinguished. 
- **Retention:** soft-deleted purged after N days; audit retained per policy; **retention job**. 
- **Encryption at rest** (DB + storage); **TLS in transit**; field-level encryption for sensitive fields if needed. **Secrets** in a secrets manager, never in code/logs. 
- **Backups** encrypted; tested restores. **Logs** scrub PII. 
- If GDPR/CCPA applies: lawful basis, DPA, data residency, sub-processor list, breach process. 

---

## 11. API design

**Style:** REST + JSON, `Content-Type: application/json`, **UTF-8**. Base `/v1`. OpenAPI 3.1. Versioned; additive changes preferred; deprecation headers. 

### Conventions

- **Resources + nouns;** verbs via HTTP methods; sub-actions with `:verb` for non-CRUD (`POST /todos/{id}:complete`, `:move`, `:assign`). 
- **`GET` reads; `POST` create (→`201` + `Location`); `PUT` full replace; `PATCH` partial (`application/merge-patch+json`); `DELETE`;** `204` no body. `HEAD`/`OPTIONS`. 
- **Cursor pagination** (`?cursor=&limit=`, `next_cursor`); never offset for large sets. **Stable sort** `(sort, id)`. 
- **Filtering/sorting:** `?status=open&assignee=me&due=overdue&tag=work&q=...&sort=due_at&order=asc`. Document allowed fields. **Field selection** `?fields=`. **`include`** for related (`?include=comments,assignee`). 
- **Search:** `GET /search?q=&type=&list=`. See §12. 
- **Bulk:** `POST /todos:bulk` (array; per-item results; partial success); `POST /todos:bulk-update`. 
- **Errors: RFC 9457 `application/problem+json`:** `{type, title, status, detail, instance, errors[]}`. Codes: `400`, `401`, `403`, `404`, `409`, `412`, `422`, `429`, `500`, `503`. **`request_id`** in body + `X-Request-Id` header. 
- **`ETag`/`If-Match`** + `version`. **`Idempotency-Key`.** **`Retry-After`.** **Rate-limit headers** (`RateLimit-*`, `X-RateLimit-*`). **`Location`.** **`201`/`204`.** 
- **`Cache-Control`** for cacheable reads; `ETag`. **`CORS` allowlist.** **`Authorization: Bearer`.** **`API-Version`.** **`Accept-Language`.** 

### Example endpoints

```
Auth
  GET    /v1/me                          PATCH /v1/me
  POST   /v1/auth/logout                 GET   /v1/me/sessions   DELETE /v1/me/sessions/{id}
  GET    /v1/me/tokens                   POST  /v1/me/tokens     DELETE /v1/me/tokens/{id}

Users / Teams
  GET    /v1/users                       GET   /v1/users/{id}
  GET    /v1/teams                       POST  /v1/teams         PATCH /v1/teams/{id}
  GET    /v1/teams/{id}/members          POST  /v1/teams/{id}/members   DELETE /v1/teams/{id}/members/{uid}

Lists
  GET    /v1/lists                       POST  /v1/lists
  GET    /v1/lists/{id}                  PATCH /v1/lists/{id}    DELETE /v1/lists/{id}
  POST   /v1/lists/{id}:archive          POST  /v1/lists/{id}:unarchive
  GET    /v1/lists/{id}/members          POST  /v1/lists/{id}/members   PATCH /v1/lists/{id}/members/{uid}  DELETE ...
  GET    /v1/lists/{id}/sections         POST  /v1/lists/{id}/sections

Todos
  GET    /v1/lists/{listId}/todos        POST  /v1/lists/{listId}/todos
  GET    /v1/todos/{id}                  PATCH /v1/todos/{id}    DELETE /v1/todos/{id}
  POST   /v1/todos/{id}:complete         POST  /v1/todos/{id}:reopen
  POST   /v1/todos/{id}:assign           POST  /v1/todos/{id}:move        PATCH /v1/todos/{id}/position
  GET    /v1/todos/{id}/subtasks         POST  /v1/todos/{id}/subtasks
  GET    /v1/todos/{id}/comments         POST  /v1/todos/{id}/comments
  PATCH  /v1/comments/{id}               DELETE /v1/comments/{id}
  GET    /v1/todos/{id}/attachments      POST  /v1/todos/{id}/attachments  (presigned)
  GET    /v1/todos/{id}/reminders        POST  /v1/todos/{id}/reminders
  POST   /v1/todos/{id}/tags             DELETE /v1/todos/{id}/tags/{tagId}
  GET    /v1/todos/{id}/history          # from audit_log

  Cross-list inboxes:
  GET /v1/todos?assignee=me&status=open&due=overdue
  GET /v1/todos?assignee=me&due=today
  GET /v1/todos?list=...&status=open&sort=position

Tags
  GET /v1/tags   POST /v1/tags   PATCH /v1/tags/{id}   DELETE /v1/tags/{id}

Notifications
  GET /v1/notifications   POST /v1/notifications/{id}:read   POST /v1/notifications:read-all
  GET /v1/notifications/preferences      PATCH /v1/notifications/preferences

Realtime
  GET /v1/ws   (WebSocket)   or   GET /v1/events   (SSE)
Sync
  GET /v1/sync?since=...     POST /v1/sync

Search
  GET /v1/search?q=...

Admin
  GET/PATCH /v1/admin/users   POST /v1/admin/users/{id}:deactivate   GET /v1/admin/audit
  GET/PATCH /v1/admin/settings   GET /v1/admin/stats

Webhooks
  POST/GET/PATCH/DELETE /v1/webhooks...

Health
  GET /healthz   GET /readyz   GET /metrics   GET /v1/version
```

### Example request/response

`PATCH /v1/todos/{id}` with `If-Match`, partial body, idempotent:

```http
PATCH /v1/todos/9c2f... HTTP/1.1
Authorization: Bearer <jwt>
If-Match: "7"
Idempotency-Key: 8f3a...
Content-Type: application/merge-patch+json

{ "status": "done", "priority": 3 }
```

```http
200 OK
ETag: "8"
Content-Type: application/json

{
  "id": "9c2f...", "list_id": "...", "title": "Ship release",
  "status": "done", "priority": 3, "assignee_id": "...",
  "due_at": "2026-12-05T17:00:00Z", "due_on": "2026-12-05",
  "position": "a3", "version": 8,
  "created_at": "...", "updated_at": "...", "completed_at": "..."
}
```

On stale version: `409 Conflict` (or `412`) with `{ ...current }`. On retry with same key + body: replay stored response. 

### Realtime event example

```json
{ "seq": 10432, "type": "todo.updated", "entity_id": "9c2f...",
  "list_id": "...", "version": 8, "actor_id": "...", "at": "..." }
```

---

## 12. Search

- **v1: PostgreSQL full-text search** on `title` + `description` + `comment` (`tsvector`, `GIN`, `websearch_to_tsquery`, `ts_rank`), plus **`pg_trgm`** for fuzzy/typo tolerance and prefix search, and **`citext`** for emails. Filter by list/status/tag/assignee/due; **access control applied in `WHERE`.** 
- Keep a **`search_index`** table or materialized view if you need cross-entity search; **update synchronously** or via worker. **Search must respect permissions** — never return todos in lists you can't see. 
- **Phase 2: dedicated engine** (OpenSearch/Elasticsearch or Meilisearch/Typesense) if FTS isn't enough; **outbox → worker** indexing; still permission-filter results. 
- **"My tasks" views** (assigned to me, created by me, due today/overdue/this week, recently completed) are just filtered queries; **SavedViews** persist them. 

---

## 13. Background jobs

DB-backed queue (pg-boss) + worker process. Jobs are **idempotent**, **retryable with backoff**, **at-least-once**, **scheduled**, **deduped**, **monitored**. **Outbox** in same transaction.

- **Reminders:** scan + send. 
- **Recurrence:** advance/materialize next occurrence. 
- **Notifications:** email/push/webhook dispatch; digest. 
- **Email:** templates, retries, bounce handling. 
- **Attachments:** virus scan, thumbnails, orphan cleanup. 
- **Recurrence + due-soon scanning.** 
- **Retention / cleanup:** purge soft-deleted, expire tokens, rotate. 
- **Export / import.** 
- **Search reindex.** 
- **Audit retention.** 
- **Session/refresh cleanup.** 
- **Scheduled:** cron jobs (e.g. daily digest 8am user-local). 
- **Webhooks outbound** with signed payloads + retries + dead-letter. 

---

## 14. Reliability, backups, migrations

**Targets** (at 200 users, modest): availability 99.9%; API p95 < 150–200ms; RPO ≤ 5 min; RTO ≤ 1h. Adjust.

- **Stateless app** + **health checks** (`/healthz` liveness, `/readyz` readiness; readiness checks DB + Redis). **Graceful shutdown** drain. 
- **Retries with exponential backoff + jitter** on transient DB/network; **circuit breakers**; **timeouts everywhere**; **connection pooling**. **Idempotency** makes retries safe. **At-least-once** workers. 
- **No data loss:** DB transactions; outbox; **backups**: daily full + **WAL/PITR**, encrypted, off-site; **test restores regularly**; retain. **Read replica** optional (not needed at this scale); **HA Postgres**. 
- **Migrations:** versioned, **forward-only**, **expand→migrate→contract**, backward-compatible (add column nullable → backfill → switch → drop in a later release), run as a gated CI job, **never destructive in same release as code change**, `NOT NULL` added with default, `CONCURRENTLY` indexes, `pg_dump` before risky ops, review + rollback plan. 
- **Feature flags**; **canary/blue-green**; **rollback**; **DB migration down-paths** where safe. **Runbooks.** 
- **Degrade gracefully:** realtime optional; search optional; attachments async; email async. 

---

## 15. Observability

- **Structured JSON logs** with `request_id`, `user_id`, `org_id`, `route`, `status`, `duration`, `version`; **PII scrubbed**; **log levels**; **sampling.** 
- **OpenTelemetry** traces across API → DB → worker → queue; **metrics**: **RED** (rate/errors/duration) per route, **USE** (utilization/saturation/errors) for DB/Redis/CPU/queue depth, p50/p95/p99, DB query time, pool usage, job lag, reminder lag, cache hit, 429s, 5xx. 
- **`/metrics` Prometheus** + dashboards + **alerting** on SLO burn, error spikes, queue backlog, DB saturation, disk, backup failure. **Synthetic checks.** **Error tracking.** **Audit log separate.** 
- **Correlation `request_id`** end-to-end. **Distributed tracing** for sync endpoints. 

---

## 16. Security checklist

- **TLS 1.3 everywhere;** HSTS; secure headers (CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy). 
- **AuthN/Z** as §5; **least privilege**; **token hashing**; **rotation**; **revocation**; **MFA/SSO**; **SCIM deprovisioning.** 
- **CSRF** (cookie mode); **CORS allowlist**; **CSP**; **XSS** output encoding + safe Markdown + sanitize HTML; **no SVG/HTML uploads**; **signed URLs.** 
- **SQL injection** prevented by parameterized queries/ORM. **Input validation + size limits.** **Rate limiting** per user/IP/route; **brute-force protection**; **lockout.** 
- **Secrets manager**; no secrets in logs/code/DB plaintext; **encryption at rest**; **PII minimization**; **audit.** 
- **Dependency scanning**; **container scanning**; **SAST/DAST**; **pen-test**; **bug bounty** optional; **keep patched.** 
- **Secure SDLC:** reviews, least-privilege CI, **supply-chain** checks, **SBOM.** 
- **Account protection:** reauth for sensitive ops; **session revocation**; **IP anomaly** optional. 
- **API token** scopes + expiry. **Webhook signing** (HMAC) + timestamp + replay protection. 
- **No PII in URLs** where avoidable; **no sensitive data in query strings.** 

---

## 17. Scaling for ~200 people

**Rough capacity** (sanity check, not a load test): 200 users; typical list counts small; **total rows likely < ~1M todos**; **storage < ~50 GB + attachments**; **peak concurrency ~50–100**; **QPS low** (reads dominate; writes sparse). A **single modern PostgreSQL + one or two API replicas** has huge headroom. **Don't over-engineer.**

- **Stateless app** → add replicas trivially. **Connection pooling** (PgBouncer). **DB pool sized sensibly.** 
- **Indexes** for hot paths (§4). **Avoid N+1**; **batch**; **`EXPLAIN ANALYZE`.** **Cursor pagination.** **Project only needed fields.** 
- **Cache** hot reads (Redis) + `ETag`. **CDN** for assets + attachments. **Full-text** in PG. 
- **Read replica** only if reads ever dominate (not at 200 users). **Partitioning** only if a table explodes (e.g. `audit_log`, `notifications`, `activity`) → time-based partitioning later. **Sharding/multi-region:** not needed; schema is `org_id`-ready. 
- **Rate limiting** + **pagination caps** + **query timeouts** + **statement_timeout** protect the DB. 
- **Graceful backpressure.** **Queue** for async work so spikes don't hit DB. 

---

## 18. Deployment and operations

- **Containers**; **immutable images**; **multi-stage builds**; **non-root**; **health probes**; **resource limits.** 
- **Environments:** local (`docker-compose` + seed + mail-catcher) → CI → staging → prod. **Promote same artifact.** 
- **CI/CD:** lint, typecheck, **tests (unit + integration w/ Testcontainers + contract + E2E)**, **migration check**, build, scan, deploy. **Protected branch**; **reviews**. **Automated rollback.** 
- **12-factor:** config via **env**; **secrets manager**; **stateless**; **logs to stdout**; **graceful shutdown.** 
- **Migrations as a gated job** before app rollout (§14). **Seed data** for dev. **Database backups** + **restore drills.** 
- **Zero-downtime deploy:** rolling + readiness + **expand/contract** migrations. **Run migrations + app version compatible.** 
- **Incident response:** runbooks; on-call; **postmortems.** **Disaster recovery:** documented RTO/RPO; restore tested. 
- **Kubernetes** or simpler PaaS; **docker-compose** for small self-host. **Local dev** parity. 

---

## 19. Testing

- **Unit:** domain logic, permissions (`can(...)`), recurrence, ordering, timezone, validation. 
- **Integration:** real **Postgres (Testcontainers)**; API + DB; transaction rollback; auth; permission matrix (every role × action). 
- **Contract:** OpenAPI; **Pact**; **snapshot** of API shape; **migration tests**; **consumer** tests for clients. 
- **E2E:** Playwright against staging; **offline sync**; **realtime**. 
- **Security:** auth bypass; injection; IDOR (access other lists); **fuzz**; **rate limit**; **permission escalation.** 
- **Performance:** **k6** load test; **latency**; **soak**; **DB query** profiling. 
- **Reliability:** chaos (kill worker/DB); **restore drills**; **idempotency** replay tests; **concurrent reorder/conflict** tests. 
- **Test data** isolation; **no flakiness**; **CI gates.** 
- Keep **golden fixtures**; **regression** for bugs. 

---

## 20. Phased rollout (MVP → mature)

**Phase 0 — foundations.** Repo, CI, Postgres + migrations, OIDC SSO, `users`/`org`, health, observability, secrets, backups, **audit**, **`org_id` everywhere**, soft delete, **RFC9457 errors**, **OpenAPI**, **rate limiting**. 

**Phase 1 — core MVP.** Lists + visibility + members; **todos** (title, description, status/done, priority, assignee, due, subtasks, tags, ordering, version); **CRUD API**; **"my tasks"** inboxes; **auth/permissions**; **audit**; **tests**. Ship. 

**Phase 2 — collaboration.** **Comments + mentions**; **attachments**; **notifications** (in-app + email); **reminders**; **activity history**; **webhooks**. 

**Phase 3 — richer.** **Recurrence**; **kanban sections**; **saved views**; **full-text search**; **realtime**; **offline sync**; **teams**; **notification preferences**; **calendar/iCal**; **API tokens**; **admin panel**; **SCIM**; **export/import.** 

**Phase 4 — scale & polish.** **OpenSearch**; **CRDT** collaborative editing; **read replicas**; **multi-region**; **multi-tenant**; **advanced audit**; **compliance** packs; **analytics.** 

---

## 21. Open questions (would change the design)

- **Stack house rules:** existing language/framework, ORM, DB version, cloud, IdP, email provider, hosting (k8s vs PaaS)? 
- **IdP:** Okta / Entra ID / Google Workspace / Keycloak / none? **SCIM** available? **MFA** policy? 
- **Scope:** just personal todos + shared lists, or kanban/projects, comments, assignments, due dates, reminders, recurrence, attachments, tags, calendar? (Drives entities.) 
- **Teams/sharing model:** per-list ACL vs team-only vs org-wide? **Visibility** defaults? 
- **Realtime / offline** required in v1, or is polling acceptable? 
- **Compliance:** GDPR / CCPA / SOC 2 / HIPAA? **Data residency**? **Retention** requirements? 
- **Notifications:** email + in-app + push? **Provider**? **Quiet hours**? 
- **Attachments:** size limits; allowed types; **malware scanning**; storage provider? 
- **API consumers:** internal tools, mobile app, public API, webhooks, calendar sync? 
- **SLAs:** availability, latency, RPO/RTO? 
- **Scale later:** will it stay 200 users, grow, or become multi-tenant SaaS? (Design keeps `org_id`.) 
- **Audit/retention** requirements; **export/delete** requirements. 
- **i18n/l10n**; **timezones**; **accessibility** (backend should emit clean data; clients handle UI). 

---

## TL;DR

- **Modular monolith**, TypeScript + Fastify + Drizzle, **PostgreSQL** (source of truth + FTS + queue + outbox), **Redis**, **S3**, **OIDC SSO**; async **worker**; optional **WebSocket/SSE** realtime. 
- **Single-tenant but `org_id`-scoped**; **small scale** — prioritize correctness, permissions, reliability, observability over throughput. 
- Core entities: **Org, User, Team, List (+members), Todo (subtasks, status, priority, assignee, due, ordering, recurrence, version), Section, Tag, Comment, Attachment, Reminder, Notification, AuditLog, ApiToken, Session, Webhook.** 
- **REST `/v1`, JSON, RFC9457, cursor pagination, filtering, `ETag`/`version`, `Idempotency-Key`, optimistic concurrency, fractional-index ordering, transactions + outbox.** 
- **OIDC + PKCE, JWT + rotating refresh, RBAC + per-list ACL, least privilege, audit, CSRF/CORS, rate limiting, secure storage, encryption, backups.** 
- **Reminders + recurrence + notifications via async worker; timezone-correct UTC; fractional ordering; optional realtime + offline sync.** 
- **Backups/PITR, health checks, retries, graceful degradation, OTel observability, expand/contract migrations, CI/CD, tests incl. permission matrix + concurrency.** 
- Ship **Phase 1 MVP** first; layer collaboration, search, realtime, offline, then scale.

Want me to pick a concrete stack for your environment, produce the OpenAPI spec, write the DDL + migrations, or scaffold the repo structure? If you tell me your language/framework and IdP, I can generate the actual project.
