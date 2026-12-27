# Architecture map

This document describes the current implementation of `repair-desk`, based on the Flask app and `schema.sql` in this repository.

## At a glance

```text
Tenant / property manager ── HTTP ──> Flask app
                                      ├── auth.py ─────────────┐
                                      ├── workorders.py ───────┤
                                      ├── attachments.py       │
                                      └── webhooks.py           │
                                                               v
                                                        db.py / psycopg2
                                                               │
                                                               v
                                                          PostgreSQL

workorders.py, escalation.py ──> notify.py ── HTTP ──> mail API
attachments.py ──> local upload directory (/srv/uploads)
app factory ──> escalation.py background loop (every 5 minutes)
```

The application is a single Flask service. Blueprints own the HTTP endpoints; shared database access is centralized in `app/db.py`. There is no separate worker service or message broker.

## Startup and deployment

- `app:create_app()` in `app/__init__.py` creates the Flask app, registers the auth, work-order, attachment, and webhook blueprints, and starts the escalation loop.
- `Dockerfile` installs Python dependencies and PostgreSQL in one image, starts the local PostgreSQL service, and runs Gunicorn with four workers on port 8000.
- `app/config.py` reads `DEBUG` and `DATABASE_URL` from the environment. It also defines the upload directory, upload size limit, and mail API URL. The signing value is configured there as well.
- The schema is supplied as `schema.sql`; the app does not apply migrations or initialize tables at startup.

## HTTP surface and request paths

| Endpoint | Module | Path |
| --- | --- | --- |
| `POST /login` | `auth.py` | Looks up a user by email, checks the password hash, and returns a bearer token containing user and company IDs. |
| `GET /work-orders` | `workorders.py` | Reads orders for the token's company, then loads comments for each order. |
| `GET /work-orders/search?q=...` | `workorders.py` | Searches order titles and returns IDs, references, and titles. |
| `GET /work-orders/<id>` | `workorders.py` | Reads a work order by ID. |
| `PATCH /work-orders/<id>` | `workorders.py` | Updates status and contractor assignment, then returns the order. |
| `POST /work-orders` | `workorders.py` | Creates an open order for the token's company; if assigned, sends a contractor notification. |
| `POST /work-orders/<id>/photos` | `attachments.py` | Saves an uploaded image under the upload directory and returns its name. |
| `GET /photos?name=...` | `attachments.py` | Serves a file from the upload directory. |
| `POST /inbound-email` | `webhooks.py` | Finds a company by its configured inbox and creates an open order from the incoming message. Unknown inboxes are ignored with 204. |

`current_user()` in `auth.py` is the shared bearer-token parser used by protected endpoints. Tenant identity is represented by `company_id` and the work-order list/create paths apply it directly. The detail/update and photo paths accept an order ID without using that company ID in their data lookup or write.

## Main workflows

### Work-order creation and assignment

1. An authenticated client posts title and unit, optionally with a contractor ID.
2. `workorders.create_order()` derives the next company reference using `MAX(reference) + 1`, inserts the order, and returns its ID and reference.
3. If a contractor was supplied, `notify.notify_contractor()` fetches the contractor email and posts a notification to the configured mail API.

The inbound email route follows a similar path: it maps the recipient address to a company inbox, truncates the subject for the title, uses the sender field as the unit value, generates a reference, and inserts an open order.

### Read and search

`workorders.list_orders()` scopes the order query to the authenticated company and fetches comments separately for every returned order. Search returns a smaller result shape. The detail route fetches by ID alone. Database query helpers return dictionary-like rows via `RealDictCursor`.

### Photos

Uploads are stored on the local filesystem under `/srv/uploads/<order_id>/`; only a filename is returned to the caller. Downloads use the `name` query parameter to construct a path under the configured upload directory. Photo metadata is not stored in PostgreSQL.

### Overdue escalation

The app factory starts a daemon thread that checks open work orders, tests each order for age over 48 hours, and notifies its assigned contractor. It repeats after sleeping five minutes. Since this thread starts inside `create_app()`, the current Gunicorn configuration starts one loop per worker process.

## Data model

Defined in `schema.sql`:

- `companies`: tenant records and unique inbound email address (`inbox`).
- `users`: tenant users, each linked to a company; email is unique.
- `contractors`: contractor contact records linked to a company.
- `work_orders`: tenant-owned repairs with integer reference, title, unit, optional contractor, status, and creation timestamp.
- `comments`: work-order comments with an author user and body.

Foreign keys connect users and contractors to companies, orders to companies and contractors, and comments to orders and users. There is no uniqueness constraint on `(company_id, reference)` in the current schema.

## Where to make changes

- Add or change routes and order behavior: `app/workorders.py`.
- Change bearer parsing or login: `app/auth.py`.
- Change inbound mail mapping: `app/webhooks.py`.
- Change photo storage and retrieval: `app/attachments.py` and `app/config.py`.
- Change SQL connection behavior: `app/db.py`; update table definitions in `schema.sql` alongside model changes.
- Change contractor email delivery: `app/notify.py` and mail settings in `app/config.py`.
- Change overdue checks: `app/escalation.py`.
- Change process startup or worker count: `app/__init__.py` and `Dockerfile`.

## Scaling and operational constraints visible in this implementation

- Database access opens a connection for each `query()` call; there is no connection pool.
- List orders performs one comments query per order. Escalation also performs a separate age query for each open order.
- Reference allocation uses `MAX(reference) + 1`, without an atomic sequence or database uniqueness constraint.
- Escalation runs in each Gunicorn worker process, so a multi-worker deployment repeats the same scan and may send duplicate notifications.
- Uploads live on the container filesystem, so persistence and sharing across replicas depend on how that path is mounted.
- The webhook is an HTTP endpoint in this app; no webhook signature or delivery verification is visible in the route implementation.

