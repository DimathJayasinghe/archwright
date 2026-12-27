# Repair Desk backend architecture

This map describes the backend as implemented in this repository. The source
fingerprint at the bottom is checked by CI and during Docker image builds.
When a mapped source or runtime file changes, review this map and refresh the
fingerprint with `python scripts/check_architecture.py --write`.

## Runtime and request flow

```mermaid
flowchart LR
    Client[Company user / API client] --> Flask[Flask app<br/>app.create_app]
    Email[Inbound email provider] --> Inbound[POST /inbound-email]
    Flask --> Auth[auth blueprint]
    Flask --> Orders[workorders blueprint]
    Flask --> Photos[attachments blueprint]
    Flask --> Webhooks[webhooks blueprint]
    Auth --> DB[(PostgreSQL)]
    Orders --> DB
    Photos --> Files[(Local upload directory<br/>/srv/uploads)]
    Webhooks --> DB
    Orders --> Mail[Mail API]
    Escalator[Daemon escalation loop<br/>every 5 minutes] --> DB
    Escalator --> Mail
```

The container starts PostgreSQL and runs Gunicorn with four workers. Each
worker imports the Flask app factory; the factory registers four blueprints
and starts a daemon escalation loop. The database connection URL is read from
`DATABASE_URL` (with a local default). Uploaded photos are stored on the
container filesystem under `/srv/uploads`.

## Application modules

| Module | Responsibility and notable flow |
| --- | --- |
| `app/__init__.py` | Creates the Flask app, applies `DEBUG`, registers the blueprints, and starts the escalation loop. |
| `app/auth.py` | `POST /login` looks up a user and returns a bearer token; `current_user()` decodes the token payload for protected routes. |
| `app/workorders.py` | Lists, searches, reads, creates, and patches work orders. Creation and assignment can notify a contractor. Listing loads comments per order. |
| `app/attachments.py` | Uploads image files under an order ID and serves files from the upload directory. |
| `app/webhooks.py` | `POST /inbound-email` resolves a company by inbox and creates an open work order. Unknown inboxes return no content. |
| `app/db.py` | Opens PostgreSQL connections with dictionary-like rows and runs SQL statements. |
| `app/escalation.py` | Periodically finds open overdue orders and requests contractor notifications. |
| `app/notify.py` | Looks up contractor email addresses and posts notifications to the configured mail API. |
| `app/config.py` | Reads runtime settings for debug mode, database, uploads, upload size, and mail endpoint. |

## HTTP surface

| Route | Access and behavior |
| --- | --- |
| `POST /login` | Public login; returns a bearer token after credential lookup. |
| `GET /work-orders` | Authenticated; lists orders for the token's company and attaches comments. |
| `GET /work-orders/search?q=...` | Authenticated; searches order titles for the token's company. |
| `GET /work-orders/<order_id>` | Authenticated; returns a work order by ID. |
| `PATCH /work-orders/<order_id>` | Authenticated; updates status and contractor, then returns the order. |
| `POST /work-orders` | Authenticated; creates an open order for the token's company and optionally notifies the contractor. |
| `POST /work-orders/<order_id>/photos` | Authenticated; accepts an allowed image extension subject to the configured request-size limit. |
| `GET /photos?name=...` | Authenticated; returns a file from the upload directory. |
| `POST /inbound-email` | Webhook endpoint; maps the destination inbox to a company and creates an open order. |

Company scoping is explicit in order listing, search, and creation. Single-order
read/update and photo routes require a bearer token but use the supplied order
ID or photo name directly; inbound email resolves its company from the target
inbox. The bearer token is a base64-encoded user/company ID pair.

## Data model

`schema.sql` defines five tables. `companies` own `users`, `contractors`, and
`work_orders`. A work order may reference a contractor; `comments` reference a
work order and its authoring user. Work orders carry a company-scoped
reference, title, unit, status, and creation time. The schema uses foreign
keys for these relationships, with no explicit cascade behavior.

## External and operational dependencies

- PostgreSQL stores companies, users, contractors, work orders, and comments.
- The mail service at `MAIL_API_URL` receives contractor notification requests.
- The filesystem stores uploaded photos; the current container setup does not
  define a separate persistent volume.
- Escalation runs in each application worker because it starts in the app
  factory. A four-worker deployment therefore starts four in-process loops.
- The Docker image installs PostgreSQL and Python dependencies and launches
  Gunicorn bound to port 8000 (published as port 80 in the README example).

## Source freshness check

The following digest covers every `app/*.py` module, `schema.sql`, and
`Dockerfile`. CI and `docker build` reject a mismatch. Update the map first,
then run `python scripts/check_architecture.py --write` and commit the result.

<!-- architecture-source-sha256: 5d2af6228182094a57084b4dbbcbc72a4d6389c60ddc8bbb14abdba9f03e7f11 -->
