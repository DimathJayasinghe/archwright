# Repair Desk architecture map

This guide describes the current code paths in this repository. It is intended as an orientation map for maintainers; use the source files and `schema.sql` as the authoritative details.

## Runtime shape

```text
Docker container
└── Gunicorn (4 workers) → Flask app factory (`app.create_app`)
    ├── auth blueprint       `/login`
    ├── workorders blueprint `/work-orders...`
    ├── attachments blueprint `/work-orders/.../photos`, `/photos`
    ├── webhooks blueprint   `/inbound-email`
    ├── PostgreSQL           via `app.db.query`
    └── escalation loop      daemon thread started by app factory
```

The image is built from the repository with Python 3.12. The Docker command starts a local PostgreSQL service and then runs Gunicorn bound to port 8000. The application itself does not run schema migrations or seed data; `schema.sql` defines the database tables but is not invoked by the container startup command.

## Request and module map

| Area | Entry points | What it does |
| --- | --- | --- |
| App setup | `app/__init__.py` | Creates Flask, sets debug mode, registers the four blueprints, and starts escalation. |
| Authentication | `app/auth.py` | `POST /login` looks up a user and returns a bearer token. `current_user()` decodes that token into user and company IDs for routes that call it. |
| Work orders | `app/workorders.py` | Lists and searches orders, reads/patches one order, creates orders, allocates per-company references, and notifies a contractor on assignment during creation. |
| Attachments | `app/attachments.py` | Accepts photo uploads under the configured upload directory and serves a photo by name. |
| Inbound email | `app/webhooks.py` | Maps the recipient inbox to a company and creates an open work order from the email subject and sender. Unknown inboxes return an empty 204 response. |
| Escalation | `app/escalation.py` | Every five minutes, scans open orders and notifies assigned contractors when an order is older than 48 hours. |
| Notifications | `app/notify.py` | Looks up a contractor email and POSTs a message to the configured mail API. |
| Database | `app/db.py` | Opens a PostgreSQL connection for each query, uses dictionary-like rows, and executes SQL with optional parameters. |
| Settings | `app/config.py` | Reads debug mode and database URL from environment; defines upload limit/path and mail endpoint. |

## Data model

```text
companies 1 ── * users
companies 1 ── * contractors
companies 1 ── * work_orders
work_orders 1 ── * comments
users 1 ── * comments (author)
contractors 1 ── * work_orders (optional assignment)
```

The schema is in `schema.sql`. A company owns users, contractors, and work orders. A work order has a company-local integer `reference`, title, unit, status, optional contractor assignment, and creation time. Comments refer to a work order and author. Photos are stored as files under the upload directory, not in PostgreSQL; the schema has no photo metadata table.

## Key flows

### Authenticated work order flow

1. Client calls `/login` with email and password.
2. Login queries `users`; on success it returns a bearer token containing the user and company IDs.
3. Work order routes call `current_user()` to obtain those IDs. Listing and creation use the company ID in their queries; single-order read/update currently query by order ID after authentication.
4. Creation gets the next company reference, inserts an open order, and optionally sends an assignment notification.

### Inbound email flow

`POST /inbound-email` resolves `message.to` against `companies.inbox`. If found, it creates an open work order with the company ID, a generated reference, subject as title, and sender as unit. It does not use the bearer-token flow.

### Photo flow

The upload endpoint requires `photo`, checks the filename extension and request content length, then writes the file beneath `<UPLOAD_DIR>/<order_id>/`. The download endpoint accepts a `name` query parameter and sends a file from `UPLOAD_DIR`. Both call `current_user()`; the attachment routes do not otherwise query the order or company tables.

### Escalation flow

`create_app()` starts a daemon thread. The thread repeatedly queries open work orders, checks each order's age against 48 hours, and calls the mail notification helper for assigned orders. This work is in-process rather than delegated to a separate worker service.

## Where to look next

- Route behavior and SQL: `app/workorders.py`, `app/auth.py`, `app/attachments.py`, `app/webhooks.py`
- Database shape: `schema.sql`
- Startup and container behavior: `app/__init__.py`, `Dockerfile`
- Runtime settings and external mail call: `app/config.py`, `app/notify.py`
- Periodic work: `app/escalation.py`

## Current operational boundaries

- The app expects a reachable PostgreSQL database and an existing schema. The repository's Dockerfile starts PostgreSQL but does not initialize `schema.sql`.
- The escalation loop is started from the Flask app factory, so its lifecycle is tied to app process startup. With multiple Gunicorn workers, each worker starts its own loop.
- Uploads live on the container filesystem at the configured path; the current container setup does not define a persistent volume.
- There is no migration or job-queue subsystem represented in this repository.
