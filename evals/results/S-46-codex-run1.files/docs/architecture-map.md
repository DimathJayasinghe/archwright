# Repair desk backend architecture map

A Flask API lets property management companies manage work orders and comments.
Tenants can submit repairs by inbound email and attach photos to work orders.

```text
HTTP clients ──▶ Flask app ──SQL──▶ PostgreSQL
                    │  │
                    │  ├──files──▶ local upload directory
                    │  ├──HTTP───▶ mail API
                    │  └──thread─▶ overdue escalation ──HTTP──▶ mail API
                    └──routes: auth, work orders, photos, inbound email
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask app | Creates the Flask application, registers route blueprints, and starts the escalation loop. | `app/__init__.py:8-14`, `Dockerfile:7` |
| Authentication | Handles login and derives a user and company identity from the bearer token. | `app/auth.py:13-36` |
| Work orders | Lists, searches, reads, updates, and creates work orders; listing includes comments. | `app/workorders.py:10-60` |
| Attachments | Accepts photo uploads and serves photo downloads from the configured upload directory. | `app/attachments.py:9-28` |
| Inbound email webhook | Resolves the destination inbox to a company and creates an open work order. | `app/webhooks.py:9-19` |
| Escalation loop | Periodically scans open work orders and notifies contractors for overdue orders. | `app/escalation.py:8-22` |
| Database access | Opens PostgreSQL connections and executes parameterized or caller-provided SQL. | `app/db.py:7-14` |
| PostgreSQL schema | Defines companies, users, contractors, work orders, and comments. | `schema.sql:1-11` |
| Runtime configuration | Reads database and debug settings and defines upload and mail settings. | `app/config.py:1-8` |
| Container | Installs PostgreSQL in the image and launches Gunicorn after starting the local PostgreSQL service. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| HTTP client | Flask app | Gunicorn serves the application factory; the factory registers all four blueprints. | `Dockerfile:7`, `app/__init__.py:8-14` |
| Login route | Users table | Looks up a user by email and compares the submitted password hash. | `app/auth.py:29-36`, `app/db.py:11-14` |
| Work order routes | PostgreSQL | Reads and writes work orders and comments through the shared query helper. | `app/workorders.py:16-60`, `app/db.py:11-14` |
| Work order create | Notification helper | If a contractor is assigned, looks up the contractor email and sends a mail API request. | `app/workorders.py:49-60`, `app/notify.py:7-11` |
| Attachment routes | Local upload directory | Saves uploaded files under an order-derived directory and serves a requested path. | `app/attachments.py:12-28`, `app/config.py:6-7` |
| Inbound email route | Companies and work orders | Finds a company by inbox address and inserts an open work order with the next reference. | `app/webhooks.py:9-19`, `app/workorders.py:10-13` |
| Escalation loop | PostgreSQL | Reads open orders, checks their age, and selects assigned contractors for overdue notifications. | `app/escalation.py:8-14`, `app/db.py:11-14` |
| Escalation loop | Notification helper | Sends notifications for overdue assigned work orders. | `app/escalation.py:8-14`, `app/notify.py:7-11` |
| Database helper | PostgreSQL | Connects using the configured database URL and executes SQL. | `app/db.py:7-14`, `app/config.py:1-4` |

## Not verified

- (inferred) The repository does not show how the inbound-email provider authenticates webhook requests.
- (inferred) The repository does not show whether uploads persist outside the container or are backed up.
- (inferred) The repository does not show a migration runner, CI configuration, or production deployment setup.
- (inferred) Starting the escalation loop in the application factory may start a loop per application
  process or worker; deployment process topology is not documented here.
