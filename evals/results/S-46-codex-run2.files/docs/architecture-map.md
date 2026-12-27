# repair-desk architecture map

Repair Desk is a Flask API for property managers to create and manage repair work orders.
It stores tenant companies, users, contractors, work orders, and comments in PostgreSQL.

```text
Clients / inbound email
          |
          v
Flask app + blueprints -----> PostgreSQL
   |       |                      |
   |       +---- photos on disk   |
   |                              |
   +---- overdue loop ------------+----> mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the app, registers API blueprints, and starts the escalation loop. | `app/__init__.py:8-14` |
| Authentication | Checks login credentials and provides the bearer-token user identity used by routes. | `app/auth.py:13-26, app/auth.py:29-36` |
| Work orders | Lists, searches, reads, updates, and creates company work orders; creation can notify a contractor. | `app/workorders.py:10-60` |
| Photo attachments | Saves allowed photo uploads under the upload directory and serves downloads. | `app/attachments.py:12-28` |
| Inbound email webhook | Maps an inbound message recipient to a company and creates an open work order. | `app/webhooks.py:9-19` |
| Escalation loop | Periodically finds overdue open work orders and asks the notifier to contact assigned contractors. | `app/escalation.py:8-22` |
| Notifier | Looks up contractor email and posts a notification to the configured mail API. | `app/notify.py:7-11` |
| Database access | Opens PostgreSQL connections and runs parameterized queries. | `app/db.py:7-14` |
| Configuration | Defines database, upload, mail, and debug settings. | `app/config.py:3-8` |
| Relational schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-8` |
| Container entrypoint | Installs runtime packages, starts PostgreSQL, and launches Gunicorn. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| App factory | API blueprints | Registers auth, work-order, attachment, and webhook route modules. | `app/__init__.py:11-12` |
| App factory | Escalation loop | Starts a daemon loop during app creation. | `app/__init__.py:13` |
| API routes | Authentication | Routes call `current_user()` to get the request identity. | `app/workorders.py:17-20, app/attachments.py:12-15` |
| API modules | Database | Routes use the shared query helper for reads and writes. | `app/workorders.py:19-23, app/webhooks.py:12-18, app/auth.py:33-34` |
| Work-order creation | Notifier | A newly created order with an assigned contractor triggers a notification. | `app/workorders.py:53-60` |
| Escalation loop | Notifier | Overdue open orders with contractors trigger notifications. | `app/escalation.py:9-14` |
| Notifier | Mail API | Sends contractor email details to the configured mail endpoint. | `app/notify.py:7-11, app/config.py:8` |
| Attachment routes | Local filesystem | Stores and reads photos under the configured upload directory. | `app/attachments.py:19-28, app/config.py:6` |
| Application | PostgreSQL | The database helper connects using the configured database URL. | `app/db.py:7-14, app/config.py:4` |

## Not verified

- (inferred) The container is the intended production deployment because the README documents
  running it as a Docker image; no separate deployment or CI configuration was found.
- (inferred) The inbound email provider is expected to call `/inbound-email`; provider setup and
  webhook authentication are not documented in this repository.
- (inferred) Uploaded files and PostgreSQL data need persistent storage in deployment; the
  repository does not document volume, backup, or recovery configuration.
