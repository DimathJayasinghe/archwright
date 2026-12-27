# Repair Desk architecture map

Repair Desk is a Flask API for property managers to receive and track repair work orders. The repository is intentionally small: HTTP routes live in Flask blueprints under `app/`, PostgreSQL access is centralized in `app/db.py`, and the schema is defined in `schema.sql`.

## Runtime shape

```text
HTTP client / inbound mail provider
            |
            v
       Flask app (app.create_app)
       |       |       |       |
      auth  workorders attachments webhooks
       |       |       |       |
       +-------+-------+-------+----> app.db.query -> PostgreSQL
                       |
                       +----> app.notify -> external mail API
       app.create_app also starts an escalation loop
         -> app.escalation -> app.notify -> external mail API
```

`app.create_app()` registers the `auth`, `workorders`, `attachments`, and `webhooks` blueprints, applies the `DEBUG` setting, then starts the escalation loop. The Docker image installs PostgreSQL and starts it in the same container before launching Gunicorn. The application expects the schema in `schema.sql` to exist; the Dockerfile does not apply it automatically.

## Main modules and routes

| Module | Routes / role | Important dependencies |
| --- | --- | --- |
| `app/auth.py` | `POST /login`; `current_user()` reads a bearer token for protected routes | `app.db.query` |
| `app/workorders.py` | `GET /work-orders`, `GET /work-orders/search`, `GET/PATCH /work-orders/<id>`, `POST /work-orders`; reference allocation | auth, DB, notifications |
| `app/attachments.py` | `POST /work-orders/<id>/photos`, `GET /photos`; stores and serves uploaded files | auth, filesystem config |
| `app/webhooks.py` | `POST /inbound-email`; maps an inbox address to a company and creates an open work order | DB, reference allocation |
| `app/escalation.py` | Polls open work orders every five minutes and sends overdue notifications | DB, notifications |
| `app/notify.py` | Looks up a contractor and sends a message to the configured mail API | DB, HTTP client, config |
| `app/db.py` | Opens PostgreSQL connections and executes parameterized queries | `DATABASE_URL` |
| `app/config.py` | Environment and application settings | environment variables / constants |

Protected work-order and photo routes call `current_user()`. Login finds a user by email and returns a bearer token. Work-order listing filters by the user's company and includes each order's comments. Search also filters by company. The single-order GET/PATCH route currently looks up and updates by order ID after authentication, without applying the user's company ID to that query. Inbound email is a separate unauthenticated integration path keyed by the destination inbox.

## Data model

`schema.sql` defines five tables:

```text
companies 1 --- * users
          1 --- * contractors
          1 --- * work_orders 1 --- * comments
```

- `companies` holds tenant identity and a unique inbound email address (`inbox`).
- `users` belong to a company and hold login email and password hash.
- `contractors` belong to a company and hold a notification email.
- `work_orders` belong to a company, have a company-local integer reference, status, unit, title, and optional contractor.
- `comments` belong to a work order and reference the user who authored them.

Photos are not represented in PostgreSQL. The upload route writes files below `UPLOAD_DIR`, organized by work order ID; the download route accepts a name query parameter.

## Request and background flows

1. **Login:** `/login` queries users by email, checks the supplied password, and returns a bearer token containing user and company IDs.
2. **Create work order:** authenticated request -> company-local next reference -> insert open order -> optional contractor notification.
3. **Inbound email:** destination inbox -> company lookup -> company-local next reference -> insert open order using the email subject and sender fields.
4. **List work orders:** authenticated request -> company-filtered query -> one comments query per order -> JSON response.
5. **Escalation:** each app creation starts a daemon loop; every five minutes it scans open orders, checks age against 48 hours, then notifies assigned contractors.

## Configuration and deployment

`DATABASE_URL` and `DEBUG` can be set via environment variables. Uploads go to `/srv/uploads`; the maximum declared upload size is 10 MiB. The mail endpoint and signing configuration are in `app/config.py`. The supplied container command runs Gunicorn with four worker processes, so each worker's app creation starts its own escalation thread. Persistent upload storage and database/schema initialization need to be provided by the deployment environment if the container is replaced or scaled out.

## Where to start when changing behavior

- API behavior and SQL: `app/workorders.py` and `app/webhooks.py`.
- Authentication and tenant identity: `app/auth.py`.
- Tables and relationships: `schema.sql`.
- External mail side effects: `app/notify.py`.
- Scheduled escalation: `app/escalation.py`.
- Runtime wiring and deployment defaults: `app/__init__.py`, `app/config.py`, and `Dockerfile`.
