# Architecture map: repair-desk

Tenants of property management companies report repairs; each company tracks its work orders,
assigns contractors, and receives photos. One Flask app, one PostgreSQL database, one container.

```text
            ┌─────────────────────────────────────┐
            │ Clients                             │
            │ API callers, inbound email sender   │
            └──────────────────┬──────────────────┘
                               │ 1 HTTP: JSON, photo uploads
                               ▼
            ┌─────────────────────────────────────┐
            │ Flask app                           │
            │ 4 gunicorn workers                  │
            │ each also runs an escalation thread │
            └──────────────────┬──────────────────┘
                               │ 2 SQL, photo files, mail requests
         ┌─────────────────────┼─────────────────────┐
         ▼                     ▼                     ▼
┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐
│ PostgreSQL      │   │ Photo folder    │   │ Mail API        │
│ same container  │   │ same container  │   │ external, HTTPS │
└─────────────────┘   └─────────────────┘   └─────────────────┘
```

New here? Read `create_app` first, then the work orders module: most of the behavior is there.

## Parts

| Part | What it does | Code |
| - | - | - |
| Container | one image installs PostgreSQL and the app; starts the database, then 4 gunicorn workers on port 8000 | `Dockerfile:1-7` |
| App factory | builds the Flask app, registers the four route modules, starts the escalation loop | `app/__init__.py:8-14` |
| Configuration | debug flag and database URL come from the environment, with defaults; signing secret, upload folder, size limit, and mail URL are constants in the file | `app/config.py:3-8` |
| Database access | `query` opens a new connection per call (no pool) and runs one statement in its own transaction | `app/db.py:7-14` |
| Login | `POST /login` compares a SHA-1 password hash and returns a token | `app/auth.py:13-14, app/auth.py:29-36` |
| Token | base64 of user id and company id, unsigned; `current_user` decodes it and trusts the ids | `app/auth.py:17-18, app/auth.py:21-26` |
| Work order list | `GET /work-orders` returns the caller's company's orders, with one comments query per order | `app/workorders.py:16-24` |
| Work order search | `GET /work-orders/search` matches titles within the caller's company | `app/workorders.py:27-33` |
| Single work order | `GET` and `PATCH /work-orders/<id>` read an order or set its status and contractor; looked up by id only, not by company | `app/workorders.py:36-46` |
| Work order creation | `POST /work-orders` inserts an open order | `app/workorders.py:49-60` |
| Reference numbers | next number per company is the current maximum plus one, starting at 1001; read separately from the insert | `app/workorders.py:10-13` |
| Photos | upload by work order, with extension and size checks; download by path under the upload folder | `app/attachments.py:12-21, app/attachments.py:24-28` |
| Inbound email | `POST /inbound-email` turns a message into an open work order for the company owning the inbox; no caller check | `app/webhooks.py:9-19` |
| Escalation | every 5 minutes, finds open orders older than 48 hours that have a contractor; does not record that a reminder was sent | `app/escalation.py:8-14, app/escalation.py:17-23` |
| Notifier | looks up a contractor's email address and sends the work order number | `app/notify.py:7-11` |
| Companies and people | companies (each with a unique inbox), their users, and their contractors | `schema.sql:1-5` |
| Work orders and comments | orders belong to a company and may have a contractor; comments belong to an order. Reference numbers have no unique constraint | `schema.sql:6-11` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Gunicorn workers | App factory | the start command names `create_app()` as the app to serve | `Dockerfile:7` |
| App factory | Route modules | registers login, work orders, photos, and inbound email | `app/__init__.py:11-12` |
| App factory | Escalation | starts one background thread per app instance | `app/__init__.py:13, app/escalation.py:17-23` |
| Login | PostgreSQL | reads the user by email | `app/auth.py:33` |
| Work order routes | Token | every route calls `current_user` first | `app/workorders.py:16-18, app/workorders.py:27-29, app/workorders.py:36-38, app/workorders.py:49-51` |
| Photo routes | Token | both routes call `current_user`, but do not use the company it returns | `app/attachments.py:12-14, app/attachments.py:24-26` |
| Work order creation | PostgreSQL | inserts the order with the next reference number | `app/workorders.py:53-57` |
| Work order creation | Notifier | if a contractor was given, sends the email inside the request | `app/workorders.py:58-59` |
| Photos | Photo folder | saves to and serves from local disk; nothing is written to the database | `app/attachments.py:19-20, app/attachments.py:27-28` |
| Inbound email | Reference numbers | reuses `next_reference` from the work orders module when inserting | `app/webhooks.py:16-18` |
| Escalation | PostgreSQL | reads all open orders, then checks the age of each with its own query | `app/escalation.py:9-12` |
| Escalation | Notifier | sends a reminder for each overdue order | `app/escalation.py:13-14` |
| Notifier | Mail API | HTTPS POST with the signing secret as bearer token; no timeout, and the response is not checked | `app/notify.py:9-11` |

## Not verified

- How `schema.sql`, the database role, and the database itself get created. Nothing in the repository
  does it, so a fresh container probably needs manual setup (inferred).
- How production runs. The README shows a plain `docker run` with no volume; if that is how it is
  deployed, replacing the container loses the database and the photos (inferred).
- Which service calls the inbound email route, and what serves TLS in front of the app (inferred to
  exist outside this repository).
- How comments, users, companies, and contractors are created. No route writes them (inferred: by hand
  or by another tool).
