# Repair Desk architecture map

Repair Desk is a Flask backend for property managers to create and track tenant repair
work orders. It stores company, user, contractor, work order, and comment data in PostgreSQL,
and accepts photos and inbound email while sending contractor notifications.

```text
Tenant / manager ──HTTP──▶ Flask API ──SQL──▶ PostgreSQL
                                  ├──file──▶ Local upload directory
                                  └──HTTP──▶ Mail API
Inbound email ──HTTP──▶ Flask webhook ──SQL──▶ PostgreSQL
Flask process ──periodic SQL + HTTP──▶ PostgreSQL / Mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask application | Registers the API blueprints and starts escalation polling | `app/__init__.py:8-14` |
| Authentication API | Logs users in and builds the bearer token returned to clients | `app/auth.py:13-36` |
| Work order API | Lists, searches, reads, updates, and creates company work orders | `app/workorders.py:10-60` |
| Attachment API | Accepts and serves work order photos from the upload directory | `app/attachments.py:8-28` |
| Inbound email webhook | Turns messages addressed to a company inbox into work orders | `app/webhooks.py:6-19` |
| Escalation poller | Finds open work orders older than 48 hours every five minutes | `app/escalation.py:8-23` |
| PostgreSQL access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| PostgreSQL schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Mail integration | Sends contractor notification requests to the configured mail endpoint | `app/notify.py:7-11` |
| Container runtime | Installs PostgreSQL and runs Gunicorn with the Flask app | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask application | API blueprints | Registers auth, work orders, attachments, and webhooks | `app/__init__.py:11-12` |
| Flask application | Escalation poller | Starts a background escalation loop during app creation | `app/__init__.py:13-13` |
| Authentication API | PostgreSQL | Looks up account data by email during login | `app/auth.py:29-36, app/db.py:11-14` |
| Work order API | PostgreSQL | Reads and writes company work orders and comments | `app/workorders.py:16-57, app/db.py:11-14` |
| Work order API | Mail integration | Notifies an assigned contractor when creating a work order | `app/workorders.py:58-59, app/notify.py:7-11` |
| Attachment API | Local upload directory | Saves uploads and serves a requested photo | `app/attachments.py:12-28, app/config.py:6-7` |
| Inbound email webhook | PostgreSQL | Resolves company inbox and inserts an open work order | `app/webhooks.py:9-19, app/db.py:11-14` |
| Escalation poller | PostgreSQL | Scans open work orders and checks their age | `app/escalation.py:8-12, app/db.py:11-14` |
| Escalation poller | Mail integration | Notifies the assigned contractor for overdue orders | `app/escalation.py:13-14, app/notify.py:7-11` |
| Mail integration | Mail API | Posts a contractor message using configured endpoint and token | `app/notify.py:7-11, app/config.py:3-8` |

## Not verified

- Production hosting, database persistence, backup and restore procedures, and mail provider are
  (inferred) because deployment configuration beyond the local Dockerfile is not present.
- Whether the background loop is intended to run once per deployment or once per Gunicorn worker
  is (inferred) from its startup inside application creation.
