# Repair Desk architecture map

Repair Desk is a Flask API for property managers to create and track repair work orders.
It stores tenant and work-order data in PostgreSQL and sends contractor email notifications.

```text
Clients ──HTTP──> Flask app ──SQL──> PostgreSQL
                     │
                     ├──HTTP──> Mail API
                     ├──files──> Local upload directory
                     └──thread──> Overdue escalation loop ──SQL/HTTP──┘
Inbound email provider ──HTTP──> Flask webhook ──SQL──> PostgreSQL
```

## Parts

| Part | What it does | Code |
| - | - | - |
| App factory | Creates Flask and registers auth, work-order, attachment, and webhook routes; starts the escalation loop. | `app/__init__.py:1-14` |
| Authentication | Handles login and decodes bearer tokens into user and company IDs. | `app/auth.py:13-36` |
| Work orders | Lists, searches, reads, updates, and creates work orders; creation can notify a contractor. | `app/workorders.py:10-60` |
| Attachments | Accepts photo uploads and serves photos from the configured upload directory. | `app/attachments.py:8-28` |
| Inbound email | Maps an inbound address to a company and creates an open work order. | `app/webhooks.py:6-19` |
| Escalation loop | Checks open work orders every five minutes and notifies assigned contractors after 48 hours. | `app/escalation.py:8-23` |
| Database access | Opens PostgreSQL connections and runs parameterized queries. | `app/db.py:1-14` |
| Notification client | Looks up contractor email and posts a message to the mail API. | `app/notify.py:1-11` |
| Relational schema | Defines companies, users, contractors, work orders, and comments with foreign keys. | `schema.sql:1-11` |
| Container runtime | Builds the Python app image and starts PostgreSQL plus Gunicorn when the container runs. | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| App factory | Route modules | Registers each module's blueprint when the app is created. | `app/__init__.py:8-13` |
| Login route | PostgreSQL | Reads user credentials by email to validate login. | `app/auth.py:29-36` |
| Work-order routes | PostgreSQL | Read and mutate work orders and fetch related comments. | `app/workorders.py:16-24, 27-46, 49-57` |
| Work-order creation | Notification client | Assigned contractor is notified with the new work-order reference. | `app/workorders.py:49-60` |
| Attachment routes | Local upload directory | Writes uploaded photos and serves a requested photo. | `app/attachments.py:12-28` |
| Inbound email route | PostgreSQL | Resolves the recipient inbox to a company and inserts a work order. | `app/webhooks.py:9-19` |
| Escalation loop | PostgreSQL | Reads open work orders and checks their age. | `app/escalation.py:8-12` |
| Escalation loop | Notification client | Notifies a contractor when an assigned open order is overdue. | `app/escalation.py:13-14` |
| Database helper | PostgreSQL | Connects using the configured database URL and executes SQL. | `app/db.py:4-14` |
| Notification client | Mail API | Posts a contractor notification with an authorization header. | `app/notify.py:7-11` |

## Not verified

- (inferred) The inbound-email route is intended to be called by an external email provider;
  provider identity and request validation are not shown in this repository.
- (inferred) The upload directory must be persistent and shared if the service runs in multiple
  containers; the repository does not show a production storage setup.
- (inferred) The app factory's escalation thread may run once per worker process; deployment
  coordination for a single scheduler is not shown.
