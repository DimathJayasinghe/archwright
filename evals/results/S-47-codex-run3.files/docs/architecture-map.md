# Repair desk architecture map

Repair desk lets property management companies track tenant repair work orders,
assign contractors, and attach photos. It accepts work orders through its Flask API
and an inbound email webhook, and periodically escalates overdue open orders.

```text
Tenant / staff ──HTTP──> Flask app ──SQL──> PostgreSQL
Email service ──webhook──> Flask app
Flask app ──photo files──> Local upload directory
Escalation thread ──HTTP──> Mail API
```

## Parts

| Part | What it does | Code |
| - | - | - |
| Flask application | Creates the app, registers route blueprints, and starts escalation | `app/__init__.py:8-14` |
| Authentication API | Looks up users at login and accepts bearer tokens on protected routes | `app/auth.py:21-26, app/auth.py:29-36` |
| Work order API | Lists, searches, reads, updates, and creates work orders | `app/workorders.py:10-13, app/workorders.py:16-24, app/workorders.py:27-34, app/workorders.py:36-46, app/workorders.py:49-60` |
| Photo API | Saves uploads to a per-order directory and serves photo files | `app/attachments.py:12-21, app/attachments.py:24-28` |
| Inbound email webhook | Converts mail addressed to a configured company inbox into an open work order | `app/webhooks.py:9-19` |
| Escalation worker | Checks open orders and sends notifications for orders older than 48 hours every five minutes | `app/escalation.py:8-15, app/escalation.py:17-23` |
| Database access | Opens PostgreSQL connections and executes parameterized queries | `app/db.py:7-14` |
| Data schema | Defines companies, users, contractors, work orders, and comments | `schema.sql:1-11` |
| Container runtime | Installs PostgreSQL and Python dependencies, then runs Gunicorn with four workers | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| Flask application | Route modules | Registers authentication, work order, photo, and webhook routes | `app/__init__.py:11-12` |
| Flask application | Escalation worker | Starts a daemon escalation thread during app creation | `app/__init__.py:13` |
| Authentication API | PostgreSQL | Reads user credentials by email during login | `app/auth.py:33-34` |
| Work order API | PostgreSQL | Reads and writes work orders and comments | `app/workorders.py:11-13, app/workorders.py:19-23, app/workorders.py:31-33, app/workorders.py:41-46, app/workorders.py:53-57` |
| Work order API | Mail API | Notifies the assigned contractor after work order creation | `app/workorders.py:58-60` |
| Photo API | Local upload directory | Writes uploaded files under the order ID and reads files by requested name | `app/attachments.py:19-21, app/attachments.py:27-28` |
| Inbound email webhook | PostgreSQL | Resolves the receiving company and inserts an open work order | `app/webhooks.py:12-18` |
| Inbound email webhook | Work order API | Uses the work order reference generator for the new order | `app/webhooks.py:4, app/webhooks.py:16-18` |
| Escalation worker | PostgreSQL | Selects open work orders and checks each order age | `app/escalation.py:9-12` |
| Escalation worker | Mail API | Notifies the contractor when an assigned open order is overdue | `app/escalation.py:13-14, app/notify.py:7-11` |
| Database access | PostgreSQL | Connects using the configured database URL | `app/db.py:4, app/db.py:7-8` |

## Not verified

- (inferred) The container is the intended deployment unit; no external deployment
  configuration or managed database setup is present in this repository.
- (inferred) Uploaded photos are expected to remain available across app restarts;
  the repository does not show persistent-volume configuration or retention policy.
- (inferred) The mail API endpoint is a placeholder; no provider contract or webhook
  authentication configuration is present here.
