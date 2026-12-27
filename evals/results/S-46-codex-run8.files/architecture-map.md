# Repair Desk architecture map

Repair Desk is a Flask API for company-scoped repair work orders, photo attachments,
and contractor notifications.
PostgreSQL stores companies, users, contractors, work orders, and comments; inbound
email can create work orders.

```text
Clients / inbound email
          |
          v
 Flask app and blueprints -----> PostgreSQL
          |                         ^
          +----> local photo files  |
          +----> mail API           |
          +----> escalation loop ---+
```

## Parts

| Part | What it does | Code |
| - | - | - |
| App factory | Creates Flask and registers API routes; starts escalation | `app/__init__.py:8-14` |
| Authentication | Logs in users and reads IDs from bearer tokens | `app/auth.py:13-26, 29-36` |
| Work orders | Handles order CRUD, search, and comment loading | `app/workorders.py:10-13, 16-60` |
| Attachments | Accepts photos and serves downloads from local storage | `app/attachments.py:8-28` |
| Inbound email | Matches an inbox and creates an open work order | `app/webhooks.py:6-19` |
| Escalation | Checks overdue orders and notifies assigned contractors | `app/escalation.py:8-23` |
| Notification | Looks up contractor email and calls the mail API | `app/notify.py:7-11` |
| Database access | Opens PostgreSQL connections and runs parameterized queries | `app/db.py:7-14` |
| Relational schema | Defines core company and work order records | `schema.sql:1-11` |
| Container entrypoint | Installs packages and starts PostgreSQL with Gunicorn | `Dockerfile:1-7` |

## Connections

| From | To | What happens | Code |
| - | - | - | - |
| App factory | API blueprints | Registers four API route groups | `app/__init__.py:11-12` |
| App factory | Escalation loop | Starts the background overdue-order checker | `app/__init__.py:13` |
| Auth routes | Database access | Looks up login credentials | `app/auth.py:33-34` |
| Work order routes | Database access | Reads and writes work orders and comments | `app/workorders.py:19-23, 31-33, 41-46, 53-57` |
| Inbound email | Database access | Finds the company and inserts the new order | `app/webhooks.py:12-18` |
| Work order creation | Notification | Notifies an assigned contractor | `app/workorders.py:58-60` |
| Escalation loop | Database access | Queries open orders and checks their age | `app/escalation.py:8-12` |
| Escalation loop | Notification | Notifies contractors for overdue orders | `app/escalation.py:13-14` |
| Notification | Mail API | Sends contractor email with configured authorization | `app/notify.py:3-4, 7-11` |
| Attachments | Local filesystem | Saves uploads and reads them for download | `app/attachments.py:19-20, 24-28` |
| Database access | PostgreSQL | Connects using the configured URL and runs SQL | `app/db.py:4, 7-14` |

## Not verified

- (inferred) The mail API URL and upload directory are expected to be reachable in the
  runtime environment; repository code does not show their provisioning.
