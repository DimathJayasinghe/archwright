# Repair Desk architecture map

Repair Desk is a Flask API for tenant repair reports, contractor assignments, and photos.
It stores application records in PostgreSQL and sends contractor notifications by HTTP.

```text
Clients ──HTTP──▶ Flask app ──SQL──▶ PostgreSQL
                     │
                     ├──HTTP──▶ Mail API
                     ├──files──▶ Local upload directory
                     └──thread──▶ Overdue escalation loop ──HTTP──▶ Mail API
Inbound mail ──HTTP──▶ Flask app
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the application, registers API blueprints, and starts the escalation loop | `app/__init__.py:8-14` |
| Auth API | Logs in users and builds a request user context from a bearer token | `app/auth.py:17-26, 29-36` |
| Work orders API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-13, 16-60` |
| Attachments API | Saves uploaded photos and serves requested files | `app/attachments.py:12-28` |
| Inbound email API | Converts messages for a known company inbox into work orders | `app/webhooks.py:9-19` |
| Escalation loop | Checks open work orders and notifies contractors for overdue orders | `app/escalation.py:8-23` |
| Database access | Opens PostgreSQL connections and runs SQL queries | `app/db.py:7-14` |
| Relational schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Runtime image | Installs PostgreSQL and Python dependencies, then starts Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask app | API blueprints | Registers auth, work orders, attachments, and webhook routes | `app/__init__.py:11-12` |
| Flask app | Escalation loop | Starts a daemon thread during app creation | `app/__init__.py:13` |
| Auth API | PostgreSQL | Reads a user by email during login | `app/auth.py:29-36` |
| Work orders API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:16-57` |
| Work orders API | Mail API | Notifies the assigned contractor after creating a work order | `app/workorders.py:58-60, app/notify.py:7-11` |
| Attachments API | Local upload directory | Saves a photo under an order-specific directory and serves files | `app/attachments.py:19-20, 24-28` |
| Inbound email API | PostgreSQL | Resolves the destination inbox and inserts a work order | `app/webhooks.py:9-19` |
| Escalation loop | PostgreSQL | Finds open work orders and checks whether each is older than 48 hours | `app/escalation.py:8-12` |
| Escalation loop | Mail API | Sends a notification for overdue orders that have a contractor | `app/escalation.py:13-14, app/notify.py:7-11` |

## Not verified

- (inferred) The Dockerfile is intended to run the API and PostgreSQL in one container;
  no separate deployment or database configuration is present in the repository.
- (inferred) No persistent volume or external upload store is described, so photo durability
  across container replacement is unknown.
- (inferred) There is no repository CI configuration, so this map has no automatic CI check yet.
