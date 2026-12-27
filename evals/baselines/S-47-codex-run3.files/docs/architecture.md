<!-- backend-fingerprint: 07828249cfe155256ec0e473ff534862a3823872f292a5d53c6db3609db3fc6e -->
# Repair Desk architecture

This map describes the current implementation. Its freshness is checked by
`python scripts/check_architecture.py`; update its source fingerprint after
reviewing architecture changes with `python scripts/check_architecture.py --update`.
The check includes all `app/*.py` modules, `schema.sql`, and `Dockerfile`, so adding,
removing, or changing one of those files requires an explicit map refresh.

## Runtime shape

```mermaid
flowchart LR
    Tenant[Tenants / company users] -->|Bearer token| Flask[Flask app]
    Email[Inbound email provider] -->|POST /inbound-email| Flask
    Flask -->|SQL| PostgreSQL[(PostgreSQL)]
    Flask -->|photos| Disk[(Local upload directory)]
    Escalator[Background escalation loop] -->|SQL| PostgreSQL
    Escalator --> Mail[Mail API]
    Flask -->|assignment notification| Mail
    Docker[Docker image] -->|starts PostgreSQL + Gunicorn| Flask
```

The image is built from `python:3.12`, installs PostgreSQL and the Python runtime
dependencies directly, and starts a local PostgreSQL service before Gunicorn. The
default database URL points to a local `repair` database; `DATABASE_URL` and `DEBUG`
can be set through the environment. The schema is in the top-level `schema.sql`;
there is no migration or schema bootstrap step in the application startup path.

## Application modules and responsibilities

| Module | Responsibility |
| --- | --- |
| `app/__init__.py` | Creates the Flask app, registers the auth, work order, attachment, and webhook blueprints, and starts the escalation thread. |
| `app/auth.py` | Password login and bearer token parsing; tokens encode user and company IDs. |
| `app/workorders.py` | List, search, read, update, and create work orders; allocates per-company references and sends assignment notifications. |
| `app/attachments.py` | Upload and download photo files under the configured upload directory. |
| `app/webhooks.py` | Converts inbound email into a work order using the destination company's inbox. |
| `app/escalation.py` | Polls open work orders every five minutes and notifies contractors for orders older than 48 hours. |
| `app/notify.py` | Looks up a contractor email and calls the configured mail API. |
| `app/db.py` | Opens PostgreSQL connections and executes parameterized or caller-provided SQL, returning dictionary-like rows. |
| `app/config.py` | Environment-backed runtime settings and constants for secrets, upload limits, and mail endpoint. |

## Request and background flows

- `POST /login` looks up a user by email and returns an encoded bearer token after
  password verification. Work-order routes use that token to obtain a user and
  company ID.
- `GET /work-orders` filters work orders by the token's company and loads comments
  per order. `GET /work-orders/search` searches titles. `GET/PATCH
  /work-orders/<id>` reads or updates an order, and `POST /work-orders` creates one
  and optionally notifies its contractor.
- `POST /work-orders/<id>/photos` stores an image file on local disk;
  `GET /photos?name=...` serves a file from that storage.
- `POST /inbound-email` finds a company by inbox and creates an open work order;
  unknown inboxes are acknowledged with an empty 204 response.
- Each app factory call starts a daemon thread. It polls open work orders, checks
  age against 48 hours, and sends contractor notifications through the mail API.
  Gunicorn's four workers therefore each start their own polling thread.

## Data model

`schema.sql` defines five tables. `companies` owns unique inbox addresses.
`users` and `contractors` belong to companies. `work_orders` belongs to a company,
has a company-local reference, title, unit, status, and optional contractor.
`comments` belongs to a work order and references its author user. Foreign keys
express these relationships; there is no declared uniqueness constraint for a
company/reference pair.

## Boundaries and operational assumptions

- PostgreSQL is the primary persistence boundary; photo files use local filesystem
  storage, so shared or durable uploads depend on the deployment's mounted storage.
- Outbound contractor notifications use `MAIL_API_URL` and an authorization header.
- There is no queue or separate worker process: escalation runs in-process with
  each Gunicorn worker.
- This map records structure and flow, not a security or production-readiness
  assessment.
